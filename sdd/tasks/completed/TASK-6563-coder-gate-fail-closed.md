# TASK-6563: Coder-gate hook fails closed when the engine was verified reachable

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6562
**Assigned-to**: unassigned
**Discovered-from**: `issue:469d5269653a` (ledger, tech_debt minor) — "coder-gate hook lines end in `|| true`, so an interpreter/import failure fails open"

---

## Context

`parrot sdd hooks coder-gate --hook || true` turns a missing `parrot`, a broken venv or a bad
`PYTHONPATH` into "allow". The gate itself always exits 0 and denies through JSON
(`coder_fallback_gate.py:245`), so a non-zero exit only means it could not run. This task
implements spec Module 2.

---

## Scope

**Ladder**: R6 · reuses `CODER_GATE_HOOK_LINE` (installer.py:385) and the asset line `.claude/agents/sdd-worker.md:36` · est. 3 LOC

- Set `CODER_GATE_HOOK_LINE` and `_CODER_GATE_SUFFIX` to the spec §3 M2 values.
- **Already applied from the host** (commit `30a4f27e84`): the same line in
  `.claude/agents/sdd-worker.md:36` and its regenerated `_assets/claude/agents/sdd-worker.md`.
  A worker sandbox cannot write `.claude/agents/` (`protected_paths.py`), so this task no longer
  touches either file.
- Update `test_commands_bare_and_baked` (baked gate suffix) and add
  `test_coder_gate_line_fails_closed_only_when_reachable`.
- Before closing, file the two follow-up ledger issues for the side notes of
  `issue:469d5269653a` (AC10):
  - "launcher broad except turns a preflight bug into unreachable";
  - "empty or unsafe session_id makes the coder gate deny everything".

  Both are minor, with `--discovered-from spec:FEAT-1043`.

**NOT in scope**: `CODER_MARK_HOOK_LINE` (stays `|| true`); the portable rule (TASK-6562).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | Two constants at :385-386 |
| `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py` | MODIFY | Update one test, add one |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import os, subprocess  # tests (stdlib)
from parrot.sdd import installer  # tests — verified: test_installer_coder_gate.py:9
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/installer.py
CODER_GATE_HOOK_LINE = "parrot sdd hooks coder-gate --hook || true"  # :385
_CODER_GATE_SUFFIX = " sdd hooks coder-gate --hook || true"  # :386
CODER_MARK_HOOK_LINE = "parrot sdd hooks coder-mark --hook || true"  # :387 — unchanged
def coder_gate_hook_commands(guard: str) -> tuple[str, str]:  # :391 — baked = guard base + _CODER_GATE_SUFFIX
# installer.py :1103-1104 replaces the bare CODER_GATE_HOOK_LINE text in the asset with the baked variant

# .claude/agents/sdd-worker.md:36:  `          command: 'parrot sdd hooks coder-gate --hook || true'`
# packages/ai-parrot/tests/sdd/test_installer_coder_gate.py:20 test_commands_bare_and_baked — asserts the baked "|| true" gate line
```

### Does NOT Exist
- ~~A `coder-gate` line in `.agents/agents/sdd-worker/agent.md`~~: only the claude agent
  carries it (grep count 0).
- ~~A non-zero "deny" exit in the gate~~: it always exits 0 (`coder_fallback_gate.py:245`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer_coder_gate.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#coder_gate_hook_commands"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Change the two constants. *Why*: the baked form is derived from the suffix.
2. (Done on the host, `30a4f27e84`.) The asset source line already carries the new text, and
   `_assets/` is regenerated. *Why*: the installer substitutes the exact constant text in the asset,
   so after step 1 the constant and the asset match again.
3. Update and add the tests; run the Validation Commands; file the two follow-up issues.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -cF 'CODER_GATE_HOOK_LINE = "parrot sdd hooks coder-gate --hook || true"' installer.py)
# REPLACE :385-386 with:
CODER_GATE_HOOK_LINE = 'parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
_CODER_GATE_SUFFIX = ' sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'
```
**Why**: after a failed gate, the `[ … != reachable ]` test is true unless the launcher verified
the engine, so the line ends in success (allow). Only when the engine was verified does it
reach `exit 2` (block).

### `.claude/agents/sdd-worker.md` (applied from the host — do not edit)
Line 36 already reads
`command: 'parrot sdd hooks coder-gate --hook || [ "${PARROT_SDD_CODER_PREFLIGHT:-}" != reachable ] || exit 2'`
(commit `30a4f27e84`); the two constants must match its text exactly.

### `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py` (MODIFY)
```python
# test_commands_bare_and_baked (:20-28): the expected baked gate line becomes
#   "'/venv/bin/parrot' sdd hooks coder-gate --hook || [ \"${PARROT_SDD_CODER_PREFLIGHT:-}\" != reachable ] || exit 2"
# (the coder-mark expectation stays "… || true").


def test_coder_gate_line_fails_closed_only_when_reachable() -> None:
    """A failing gate command blocks (exit 2) only when PARROT_SDD_CODER_PREFLIGHT=reachable."""
    # FILL IN: for (cmd, preflight, expected) in (("false", "reachable", 2), ("false", "", 0), ("true", "reachable", 0)):
    #   line = installer.CODER_GATE_HOOK_LINE.replace("parrot sdd hooks coder-gate --hook", cmd);
    #   env = {**os.environ, "PARROT_SDD_CODER_PREFLIGHT": preflight}; subprocess.run(["sh", "-c", line], env=env).returncode
    #   == expected — bounded by AC4
```

### FILL IN checklist
- [ ] the new test body; bounded by AC4

---

## Acceptance Criteria

- [ ] Spec AC4 holds; `check_asset_sync.py --check` passes.
- [ ] Both follow-up ledger issues are filed (AC10), and their ids are in the Completion Note.
- [ ] `ruff check` is clean on the changed Python files.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer_coder_gate.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See spec §4 Unit Tests, M2 row.

---

## Agent Instructions

1. Work in the feature worktree; confirm TASK-6562 is `done` (shared `installer.py` and test file).
2. Re-run each blueprint `grep -c`; on a count of 0, stop and report drift.
3. Set `in-progress`, commit the index; implement; run the Validation Commands.
4. Commit only this task's files; file the two follow-up issues; close with `parrot sdd task close TASK-6563 sdd-installer-fixes verified`.

---

## Completion Note


- Task: TASK-6563
- Feature: sdd-installer-fixes
- Implementation SHA: 7b529c5cc94575b10fa66e5d878eff52d8e60d0d
- Closed at (UTC): 2026-12-17T16:32:19+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Gate line fails closed when PARROT_SDD_CODER_PREFLIGHT=reachable. Merge-tier validation exit 0, only 3 baseline reds. AC10 follow-ups filed: issue:467ec4a3c053 (broad except in launcher preflight), issue:4cdde1872816 (empty/unsafe session_id denies all). |
| seat_summary | Seat: minimax · Backend: nova · Model: minimax.minimax-m2.5 · Attempts: 1 · Duration: 93.6s · Tokens: 427938 in / 4914 out |
