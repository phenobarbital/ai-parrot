# TASK-5807: Build the procedure plane in a wheel-only install without a navconfig project

**Feature**: FEAT-922 — wheel-only foreign repo: `parrot sdd` helpers and the procedure plane without a navconfig project
**Spec**: `sdd/specs/sdd-test-wheel-only-foreign-repo-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-5806
**Assigned-to**: unassigned
**Discovered-from**: `issue:0f0861c130bc`

---

## Context

`parrot sdd install` in a wheel-only foreign repo writes `sdd/procedures/sdd-workflow.yaml` but never
`.parrot/procedure/procedures.json`. `installer._install_procedure_index_step` swallows the failure as
`procedure index: skipped (FileExistsError: NavConfig initialization failed …)`, and the wheel test discards that line.
TASK-5806 removes the import-time cause. One run-time cause remains:
`resolve_skill_max_tokens()` imports `parrot.conf` while parsing skills and catches only `ImportError` (spec §2 M2).
This task also makes the wheel test name the installer's reason when the plane is missing (spec §2 M3).

---

## Scope

- `skills/parsers.py` `resolve_skill_max_tokens`: `except ImportError:` → `except (ImportError, OSError):`, with a
  one-line comment (navconfig cannot bootstrap → no deployment setting → class default; `issue:0f0861c130bc`).
- `test_wheel_only_foreign_repo.py`: `_install_all_hosts` returns the install's stdout (`str`).
  `test_wheel_only_procedure` puts the `procedure index` action line into the `procedures.json` assertion message.
- `test_sdd_helpers_import_light.py`: add `test_procedure_index_builds_without_navconfig_project` and
  `test_skill_max_tokens_falls_back_when_navconfig_cannot_bootstrap` (spec §4 M2 rows).

**NOT in scope**: the installer itself (it already builds once its imports succeed); the package roots (TASK-5806);
any change to procedure-plane content.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/skills/parsers.py` | MODIFY | `OSError` fallback in `resolve_skill_max_tokens` |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | `_install_all_hosts` returns stdout; diagnostic assertion |
| `packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py` | MODIFY | two M2 tests |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.installer import _install_procedure_index_step  # installer.py:1506
from parrot.skills.parsers import resolve_skill_max_tokens       # skills/parsers.py:60
from parrot.skills.models import SkillDefinition                 # SkillDefinition.MAX_TOKENS
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/installer.py:1506
def _install_procedure_index_step(root: Path, receipt: dict[str, Any]) -> list[str]:
    # -> [".parrot/procedure/procedures.json — built (<n> procedures)"] | ["procedure index: skipped (<reason>)"]

# packages/ai-parrot/src/parrot/skills/parsers.py:60
def resolve_skill_max_tokens(explicit: Optional[int] = None) -> int:
    # :64-69  try: from parrot.conf import SKILL_MAX_TOKENS / except ImportError: limit = SkillDefinition.MAX_TOKENS

# packaged manifest: packages/ai-parrot/src/parrot/sdd/_assets/sdd/procedures/sdd-workflow.yaml
#   (deployed by `parrot sdd install` to <repo>/sdd/procedures/sdd-workflow.yaml)

# packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py
# :685 def _install_all_hosts(repo: Path, env: dict[str, str]) -> None:  subprocess.run([... "install" ...], check=True,
#      capture_output=True) then _commit_push(repo, "sdd: install")
# :885 assert (repo / ".parrot/procedure/procedures.json").is_file()
```

### Does NOT Exist
- ~~a public `install_procedure_index()`~~: the step is the private `_install_procedure_index_step`
  (already called by `tests/sdd/test_procedure_assets.py`).

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/skills/parsers.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/skills/parsers.py#resolve_skill_max_tokens",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#_install_procedure_index_step",
    "sym:packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py#test_wheel_only_procedure"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- An explicit `max_tokens`, or an importable `parrot.conf`, still wins: a configured deployment behaves exactly as
  today.
- `test_procedure_index_builds_without_navconfig_project` runs in a fresh interpreter with the TASK-5806 prelude. It
  copies the packaged `sdd-workflow.yaml` into `<tmp>/sdd/procedures/` and calls the step, then asserts that the
  action line contains `built` and that `<tmp>/.parrot/procedure/procedures.json` exists.
- The in-process max-tokens test makes `import parrot.conf` raise `FileExistsError` (for example
  `monkeypatch.setitem(sys.modules, "parrot.conf", None)` raises `ImportError`, which is not enough; use a
  `sys.meta_path` finder or `builtins.__import__` patch that raises `FileExistsError` for `parrot.conf`).
- `black` line length 120.

---

## Implementation Blueprint

### `skills/parsers.py` (MODIFY, `:66`)
```python
        try:
            from parrot.conf import SKILL_MAX_TOKENS
        except (ImportError, OSError):
            # OSError: navconfig cannot bootstrap (no env/ project, e.g. a wheel-only foreign repo building the
            # procedure plane); no deployment setting exists, so the class default applies (issue:0f0861c130bc).
            limit = SkillDefinition.MAX_TOKENS
```

### `test_wheel_only_foreign_repo.py` (MODIFY)
```python
def _install_all_hosts(repo: Path, env: dict[str, str]) -> str:
    """Install every host into ``repo`` and commit; return the installer's stdout (its action lines)."""
    result = subprocess.run([...], cwd=repo, env=env, check=True, capture_output=True, text=True)
    _commit_push(repo, "sdd: install")
    return result.stdout

# test_wheel_only_procedure
    installed = _install_all_hosts(repo, env)
    reason = next((line.strip() for line in installed.splitlines() if "procedure index" in line), "no procedure-index line")
    assert (repo / ".parrot/procedure/procedures.json").is_file(), reason
```

---

## Acceptance Criteria

- [ ] `pytest -m '' packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_wheel_only_procedure` passes.
- [ ] The two new tests fail on `origin/dev` and pass with the change.
- [ ] The Validation Commands pass with `PYTHONPATH=packages/ai-parrot/src`.
- [ ] `ruff check` passes on every changed file.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_sdd_helpers_import_light.py packages/ai-parrot/tests/sdd/test_procedure_assets.py packages/ai-parrot/tests/integration/test_skill_on_demand.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_wheel_only_procedure packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py::test_install_then_every_documented_helper_invocation -m '' -q`

---

## Test Specification

See spec §4 Unit Tests (M2 rows) and Integration Tests.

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

**Completed by**: Claude Code (/sdd-fix fork, Opus 5.5) · 2026-12-01 · code commit `40eb04491f`

- Root cause of `issue:0f0861c130bc` confirmed. On the baseline tree, `parrot sdd install` in a wheel-only foreign repo
  printed `procedure index: skipped (FileExistsError: NavConfig initialization failed …)`. With only TASK-5806's lazy
  roots, the step still skipped: `procedure.build()` → `producers.skill_specs` → `skills.parsers.resolve_skill_max_tokens`
  → `from parrot.conf import SKILL_MAX_TOKENS` raised `FileExistsError`, and only `ImportError` was caught.
- `resolve_skill_max_tokens` now catches `(ImportError, OSError)`. An explicit limit, or an importable `parrot.conf`,
  still wins.
- `_install_all_hosts` returns the installer's stdout. `test_wheel_only_procedure` puts the `procedure index` action
  line into the `procedures.json` assertion message.
- Two tests added to `test_sdd_helpers_import_light.py`. Both fail with the `parsers.py` change reverted, and both pass
  with it.
- Validation: the fast contract files give 79 passed. `pytest -m '' …::test_wheel_only_procedure
  …::test_install_then_every_documented_helper_invocation` gives 2 passed (74 s).
- No deviation from the spec.
