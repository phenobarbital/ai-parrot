# TASK-6904: Require explicit synthetic spike input

**Feature**: FEAT-1096 - Private SDD research
**Spec**: `sdd/specs/private-sdd-research.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (1–2h)
**Depends-on**: TASK-6903
**Assigned-to**: unassigned

## Context

The developer spike defaults to an unpublished corpus. A clean checkout must demonstrate the input format without a backend.

## Scope

**Ladder**: R6 · reuses existing `--cases` option and inline evidence · est. ~5 LOC

- Replace the implicit cases path and document a synthetic JSONL record.
- Test both CLI invocations in isolation.

**NOT in scope** — Changes beyond the declared files, new dependencies, migration of operator data or history rewrites.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `scripts/spikes/tool_call_delegate_spike.py` | MODIFY | Replace the implicit cases path and document a synthetic JSONL record |
| `packages/ai-parrot/tests/sdd/test_state_tracking.py` | MODIFY | Test both CLI invocations in isolation |

## Codebase Contract (Anti-Hallucination)

### Verified Imports

Retain argparse and pathlib.Path in the script. Tests use stdlib sys, subprocess and pathlib.Path.

### Existing Signatures to Use

- `scripts/spikes/tool_call_delegate_spike.py:431` — `def main() -> None`
- `scripts/spikes/tool_call_delegate_spike.py:357` — `async def run_spike(cases_path: Path, *, needle: bool, llamacpp_url: Optional[str], needle_weights: Optional[str]=None, process_pool_timeout_s: float=60.0, skip_process_pool: bool=False) -> List[SpikeReport]`
- `scripts/spikes/tool_call_delegate_spike.py:93` — `def _build_llamacpp_schema(tools: List[Dict[str, Any]]) -> Dict[str, Any]`
- `packages/ai-parrot/tests/sdd/test_state_tracking.py:12` — `ROOT`

### Does NOT Exist

- No bundled cases file or new fixture is required. The current --out default is None.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "scripts/spikes/tool_call_delegate_spike.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_state_tracking.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:scripts/spikes/tool_call_delegate_spike.py#main",
    "sym:scripts/spikes/tool_call_delegate_spike.py#run_spike",
    "sym:scripts/spikes/tool_call_delegate_spike.py#_build_llamacpp_schema",
    "sym:packages/ai-parrot/tests/sdd/test_state_tracking.py#ROOT"
  ]
}
```

## Implementation Notes

TASK-6903 edits the same test_state_tracking.py suite first.

Use synthetic inputs in temporary repositories. Keep private data out of output, fixtures and commits.

## Implementation Blueprint

### Steps (in order)

1. Make argparse reject missing --cases before reading files so no private default is needed.
2. Document JSONL with id, instruction, tools and expected. Include abstention and an expected call with name and arguments.
3. Run the real entry point without arguments and with temporary JSONL only. Capture the exit codes without enabling a service.

### `scripts/spikes/tool_call_delegate_spike.py` (MODIFY)

```python
# scripts/spikes/tool_call_delegate_spike.py:434 · occurrences: 1 (grep -Fc)
# Anchor: parser.add_argument("--cases", type=Path, default=Path("
# In main replace the existing --cases option
    parser.add_argument("--cases", type=Path, required=True, help="Path to a JSONL case file")
# FILL IN: AC14 replace old module documentation with the schema and this synthetic record.
# {"id":"one","instruction":"Echo hi","tools":[{"name":"echo","parameters":{"type":"object","properties":{"text":{"type":"string"}}}}],"expected":{"name":"echo","arguments":{"text":"hi"}}}
# expected may also be null. Keep --out optional and both backends disabled by default.
```

**Why** — The existing run_spike reads JSONL before checking backend flags. An explicit path makes that read reproducible.

### `packages/ai-parrot/tests/sdd/test_state_tracking.py` (MODIFY)

```python
# packages/ai-parrot/tests/sdd/test_state_tracking.py:32 · occurrences: 1 (grep -Fc)
# Anchor: def test_contracts_are_tracked(
import sys

def test_spike_requires_explicit_cases(tmp_path: Path) -> None:
    """Missing input is a usage error and synthetic data needs no backend."""
    argv = [sys.executable, str(ROOT / "scripts/spikes/tool_call_delegate_spike.py")]
    # FILL IN: AC14 use subprocess.run with cwd=tmp_path and captured output.
    # Require argparse status 2 mentioning --cases and no traceback. Write synthetic
    # JSONL, pass --cases alone and assert status 0.
```

**Why** — Subprocess coverage exercises actual argparse behavior without an import-time substitution.

### FILL IN checklist

- [ ] `tool_call_delegate_spike.py` — Replace the implicit cases path and document a synthetic JSONL record. Check AC14 as applicable.
- [ ] `test_state_tracking.py` — Test both CLI invocations in isolation. Check AC14 as applicable.

## Acceptance Criteria

Covers: AC14

- [ ] Missing --cases gives usage exit 2 before access.
- [ ] The documented synthetic record and null abstention case run without private state or model calls.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_state_tracking.py::test_spike_requires_explicit_cases -q`

## Test Specification

Run the real entry point without arguments and with temporary JSONL only. Capture the exit codes without enabling a service. Run the listed checks and record the result, including any environmental skip.

## Agent Instructions

1. Use the FEAT-1096 worktree on `feat-FEAT-1096-private-sdd-research`. Read the spec, confirm prerequisites in `sdd/tasks/index/private-sdd-research.json` and recheck anchors.
2. Follow `sdd-start` for status transitions. Complete the blueprint within the table and resolve every marked decision.
3. Validate before committing only the listed implementation paths. Use `parrot sdd task finalize` with the implementation HEAD and evidence for closeout.

## Completion Note

- Task: TASK-6904
- Feature: private-sdd-research
- Implementation SHA: 5e4c2999444d68afc904c2b8f3de5096d757242e
- Closed at (UTC): 2026-12-30T02:47:25+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 252s · Tokens: n/a |
