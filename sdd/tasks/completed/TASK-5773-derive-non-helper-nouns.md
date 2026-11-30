# TASK-5773: Derive the wheel smoke test's non-helper nouns from the `parrot sdd` CLI

**Feature**: FEAT-915 — wheel smoke test skips every `parrot sdd` group without a VERBS row
**Spec**: `sdd/specs/sdd-cli-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:1cd256d1b85c`

---

## Context

`test_install_then_every_documented_helper_invocation` skips the hard-coded nouns
`{"install", "uninstall", "status", "ledger", "launch"}` and requires every other documented `(noun, verb)` to be a
`VERBS` row. `experts` is a lazily mounted group, like `ledger`, with no VERBS row. Its documented
`consult/promote/triage` verbs make the assertion at `:703` fail (spec §1). Deriving the set from the CLI fixes it
for `experts` and for any future lazy group.

---

## Scope

- `from parrot.sdd.cli import VERBS, sdd` (was `VERBS` only).
- `NON_HELPER_NOUNS = frozenset(sdd.commands) - frozenset(VERBS)`, with a comment naming the members and why they are
  skipped.
- New fixture-free test `test_non_helper_nouns_are_the_commands_without_a_verbs_row`.

**NOT in scope**: `parrot/sdd/cli.py`; VERBS rows for `experts`; the 9 NavConfig failures (`issue:f82571ff889e`);
`test_wheel_only_procedure` (`issue:0f0861c130bc`).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | derived `NON_HELPER_NOUNS` + guard test |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.cli import VERBS  # verified: test_wheel_only_foreign_repo.py:24
from parrot.sdd.cli import sdd  # verified: cli.py:71-72
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/cli.py
@click.group(name="sdd")
def sdd() -> None: ...  # line 71 — sdd.commands: experts, install, launch, ledger, status, uninstall + the VERBS nouns
VERBS: dict[str, dict[str, tuple[str, tuple[str, ...], str]]]  # line 247

# packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
# :24 from parrot.sdd.cli import VERBS
# :30-31 #: Installer verbs and the re-mounted groups that are not helper passthroughs (no VERBS row / no C3 scenario).
#        NON_HELPER_NOUNS = frozenset({"install", "uninstall", "status", "ledger", "launch"})
# :661 _collect_invocations filters `if m.group(1) not in NON_HELPER_NOUNS`
# :702-703 unknown = ...; assert not unknown, "documented (noun, verb) pairs that are not in parrot.sdd.cli.VERBS: ..."
```

### Does NOT Exist
- ~~an `experts` row in `VERBS`~~: lazy proxy group (`cli.py:421`).
- ~~`test_non_helper_nouns_are_the_commands_without_a_verbs_row`~~: added by this task.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#test_install_then_every_documented_helper_invocation"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Never resolve a lazy group: read `sdd.commands` only (no `list_commands` / `get_command` on the lazy groups).
- The module is `integration`-marked: run with `-m ''`.
- `black` line length 120.

---

## Implementation Blueprint

### `test_wheel_only_foreign_repo.py` (MODIFY)
```python
from parrot.sdd.cli import VERBS, sdd  # :24

#: Top-level `parrot sdd` commands with no VERBS row: the installer commands and the re-mounted `ledger`, `launch` and
#: (lazy) `experts` groups. They are not helper passthroughs and have no C3 scenario (issue:1cd256d1b85c).
NON_HELPER_NOUNS = frozenset(sdd.commands) - frozenset(VERBS)  # :30-31

def test_non_helper_nouns_are_the_commands_without_a_verbs_row() -> None:
    """<docstring>"""
    assert {"install", "uninstall", "status", "ledger", "launch", "experts"} <= NON_HELPER_NOUNS
    assert NON_HELPER_NOUNS.isdisjoint(VERBS)
```

---

## Acceptance Criteria

- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_non_helper_nouns_are_the_commands_without_a_verbs_row`
      passes with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `test_install_then_every_documented_helper_invocation` passes `:703`. Its only remaining failures are the 9
      NavConfig invocations of `issue:f82571ff889e`.
- [ ] `ruff check` and `black --check` pass on the changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_non_helper_nouns_are_the_commands_without_a_verbs_row -m '' -q`

---

## Test Specification

See spec §4 Unit Tests.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`.
2. **Verify the Codebase Contract** before writing code.
3. **Update the per-spec index** → `"in-progress"` with `started_at`.
4. **Implement** following the scope, the codebase contract, and the notes above.
5. **Verify** all acceptance criteria are met.
6. **Close** with `scripts/sdd/close_task.sh` (from a worktree), fill in the Completion Note.

---

## Completion Note

Implemented by `/sdd-fix` (claude-code, 2026-11-30) in commit `274ed18732`, resolving `issue:1cd256d1b85c`.

- `NON_HELPER_NOUNS = frozenset(sdd.commands) - frozenset(VERBS)`, i.e. `experts, install, launch, ledger, status,
  uninstall` today. Reading `sdd.commands` leaves both lazy groups unresolved (`_real is None`, `experts_cli` not
  imported).
- Guard test `test_non_helper_nouns_are_the_commands_without_a_verbs_row`: passes, and fails when the old literal is put
  back (mutation check).
- `test_install_then_every_documented_helper_invocation` (with `-m ''`, a wheel build): no longer fails at the VERBS
  assertion (`:703` on base). It fails later with `9/115 documented invocation(s) failed`. These are NavConfig
  bootstrap crashes in `procedure brief` (1), `finalize_task` (4) and `review_checkpoint` (4), which are red on base
  too and filed as `issue:f82571ff889e`.
- The issue body also blamed `test_wheel_only_procedure` on `:703`. That test fails at `:874` (procedure plane not
  built), filed as `issue:0f0861c130bc`. The group sibling `issue:bdc696964162` was already fixed by `99b2592d14` and
  closed by evidence.
- `ruff check` and `black --check` pass (base file conformant).
