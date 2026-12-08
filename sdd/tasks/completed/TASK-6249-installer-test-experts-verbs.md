# TASK-6249: `test_sdd_flow_in_foreign_repo` resolves `parrot sdd experts` verbs

**Feature**: FEAT-992 — SDD installer asset gates in PR CI
**Spec**: `sdd/specs/sdd-test-installer-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Discovered-from**: `issue:b7e1ccac4844`
**Assigned-to**: unassigned

---

## Context

Spec §2 D2, §3 Module 2, AC4. `test_sdd_flow_in_foreign_repo[hosts0..2]` fails on `origin/dev` with
`assert 'triage' in {}`. The packaged `/sdd-spec` and `/sdd-proposal` twins name `parrot sdd experts consult|triage|promote`.
`experts` is mounted as a lazy proxy group (`packages/ai-parrot/src/parrot/sdd/cli.py:420`), not as a `VERBS` row.
Importing `parrot.sdd.experts_cli` pulls in navconfig, so the test reads the verbs from the module's source instead.

---

## Scope

**Ladder**: R6 · reuses `test_sdd_flow_in_foreign_repo` (`packages/ai-parrot/tests/sdd/test_installer.py:495`) · est. 10 LOC

- Add a module-level helper that parses the `experts` command names from `parrot/sdd/experts_cli.py`'s source.
- In `test_sdd_flow_in_foreign_repo`, check `experts` pairs against that set and every other noun against `VERBS`.
- Add `test_experts_verbs_parsed_from_source`.

**NOT in scope**: `cli.py`, `experts_cli.py`, the skip set (`install`, `uninstall`, `status`, `ledger`, `launch`) and
any other test in the file.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | `_experts_verbs()` + `experts` branch + new test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import importlib.util                 # packages/ai-parrot/tests/sdd/test_installer.py:7 (already imported)
import re                             # :10 (already imported)
from pathlib import Path              # :13 (already imported)
from parrot.sdd.cli import VERBS      # :19 (already imported)
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `packages/ai-parrot/tests/sdd/test_installer.py` | `@pytest.mark.parametrize("hosts", [("claude",), ("codex",), ("google",)])` | 494 | 1 |
| `packages/ai-parrot/tests/sdd/test_installer.py` | `        assert verb in VERBS.get(noun, {}), (noun, verb)` | 507 | 1 |
| `packages/ai-parrot/src/parrot/sdd/experts_cli.py` | `@experts.command(name="consult")` / `"triage"` / `"promote"` | 257 / 303 / 332 | 1 each |

```python
# packages/ai-parrot/tests/sdd/test_installer.py
def test_sdd_flow_in_foreign_repo(empty_repo: Path, hosts: tuple[str, ...]) -> None: ...  # :495
#   pairs = set(re.findall(r"parrot sdd ([a-z]+) ([a-z0-9-]+)", joined))                  # :502
#   for noun, verb in pairs:
#       if noun in {"install", "uninstall", "status", "ledger", "launch"}: continue       # :505
#       assert verb in VERBS.get(noun, {}), (noun, verb)                                   # :507
```

### Does NOT Exist
- ~~`VERBS["experts"]`~~: `experts` is a `_LazyProxyGroup`, never a `VERBS` row.
- ~~a light import of `parrot.sdd.experts_cli`~~: importing it loads `parrot.experts → parrot.bots → navconfig`.
  `importlib.util.find_spec("parrot.sdd.experts_cli")` only imports the parent package `parrot.sdd`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/sdd/test_installer.py", "action": "MODIFY"}
  ],
  "contract_symbols": ["sym:packages/ai-parrot/tests/sdd/test_installer.py#test_sdd_flow_in_foreign_repo"]
}
```

---

## Implementation Notes

### Key Constraints
- Never import `parrot.sdd.experts_cli` in this test module (navconfig bootstrap, slow import).
- Locate the source with `importlib.util.find_spec(...).origin`, never with a path relative to the CWD. With
  `PYTHONPATH` pointing at the worktree, that resolves the worktree's file.

---

## Implementation Blueprint

### Steps (in order)
1. Add `_experts_verbs()` above the parametrize decorator, because both tests need it.
2. Replace the single `assert verb in VERBS…` line with the noun-aware check, because `experts` is not in `VERBS`.
3. Add `test_experts_verbs_parsed_from_source`, so the parser can never return an empty set and pass vacuously.

### `packages/ai-parrot/tests/sdd/test_installer.py` (MODIFY)
```python
# INSERT above `@pytest.mark.parametrize("hosts", [("claude",), ("codex",), ("google",)])`
# (verified: test_installer.py:494, occurrences 1)
def _experts_verbs() -> set[str]:
    """Command names of the lazy `parrot sdd experts` group, read from source (importing it loads navconfig)."""
    spec = importlib.util.find_spec("parrot.sdd.experts_cli")
    assert spec is not None and spec.origin, "parrot.sdd.experts_cli not found"
    text = Path(spec.origin).read_text(encoding="utf-8")
    return set(re.findall(r'@experts\.command\(name="([a-z0-9-]+)"\)', text))


# REPLACE line 507 (verified: occurrences 1):
#         assert verb in VERBS.get(noun, {}), (noun, verb)
# WITH:
        known = _experts_verbs() if noun == "experts" else VERBS.get(noun, {})
        assert verb in known, (noun, verb)


# INSERT after test_sdd_flow_in_foreign_repo (before `def test_rewrite_preserves_asset_names`):
def test_experts_verbs_parsed_from_source() -> None:
    """The `experts` verbs the shipped assets name are the group's real commands (issue:b7e1ccac4844)."""
    assert {"consult", "triage", "promote"} <= _experts_verbs()
```
**Why**: the assets' `parrot sdd experts …` lines are valid commands. The test only lacked a way to see the lazy
group's verbs without importing it.

### FILL IN checklist
- [ ] Nothing else in the file changes.

---

## Acceptance Criteria

- [ ] `test_sdd_flow_in_foreign_repo[*]` passes for all three hosts (spec AC4).
- [ ] `test_experts_verbs_parsed_from_source` passes.
- [ ] `packages/ai-parrot/tests/sdd/test_installer.py` passes in full (spec AC4).

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_installer.py -q`

---

## Test Specification

See the blueprint: the fixed parametrized test plus `test_experts_verbs_parsed_from_source`.

---

## Agent Instructions

1. Work inside the FEAT-992 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/sdd-test-installer-fixes.json`.
3. Follow the blueprint. Run the Validation Commands with `PYTHONPATH` set to the worktree's `packages/*/src`, and
   commit only the listed file: `feat(sdd-test-installer-fixes): TASK-6249 — resolve experts verbs in the foreign-repo test`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note


- Task: TASK-6249
- Feature: sdd-test-installer-fixes
- Implementation SHA: 291ee58d2a621ed0da4b2115a30ac54e99b37a99
- Closed at (UTC): 2026-12-08T16:18:32+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 120.7s · Tokens: 139969 in / 1877 out |
