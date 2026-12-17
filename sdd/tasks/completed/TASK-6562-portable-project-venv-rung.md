# TASK-6562: Default to the portable form when the installer runs from the repository's own venv

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3d50af5f92cb` (ledger, severity major) — "Repo-only installs bake the installer's absolute .venv path into committed agent and Codex files by default"

---

## Context

In a repo-only install there is no managed launcher, so with no explicit `--portable`
`resolve_portable_mode()` and `guard_hook_command()` bake `<venv>/bin/parrot` into committed
files, and every other developer's worker is blocked. This task implements spec Module 1: a
`project-venv` rung after the launcher rung, a `root` keyword everywhere the decision is made,
and a baked note that points to `--portable`.

---

## Scope

**Ladder**: R7 · reuses `resolve_portable_mode` (portability.py:29), `managed_launcher_on_path` (launcher.py:113), `guard_hook_command` (installer.py:352), the realpath containment pattern of `launcher.is_managed` (launcher.py:32) · est. 25 LOC

- Add `project_venv_active(root)` and the `"project-venv"` reason, as in the spec §3 M1 skeleton.
- Add `root: Path | None = None` (keyword-only) to `resolve_portable_mode`,
  `guard_hook_command`, `dangerous_hook_command` and `agy_hook_command`. Pass `root=root` at:
  - installer.py :378, :436, :699, :884, :1875 and :2342;
  - the six host-installer calls: codex :300/:601, google :311/:565, claude_code :864/:1411.
- Replace `BAKED_NOTE_TEMPLATE` with the spec §2 text.
- Add the three M1 unit tests.
- Before closing, file one follow-up ledger issue: "Baked installs should list the tracked
  files they changed" (minor, `--discovered-from spec:FEAT-1043`, about
  `sym:packages/ai-parrot/src/parrot/mcp/portability.py#resolve_portable_mode`). AC10.

**NOT in scope**: changing the sticky rule; the coder-gate line (TASK-6563); `GITIGNORE_BLOCK`
(TASK-6564); docs (TASK-6567).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/mcp/portability.py` | MODIFY | Predicate, rung, reason, `root` keyword, note text |
| `packages/ai-parrot/src/parrot/sdd/installer.py` | MODIFY | `root` keyword on 3 hook-command functions, 6 call sites |
| `packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py` | MODIFY | `root=root` at :300 and :601 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py` | MODIFY | `root=root` at :311 and :565 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py` | MODIFY | `root=root` at :864 and :1411 |
| `packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py` | MODIFY | 2 tests: predicate and rung |
| `packages/ai-parrot/tests/sdd/test_installer_coder_gate.py` | MODIFY | 1 test: guard bare in a project venv |
| `packages/ai-parrot/tests/sdd/test_installer.py` | MODIFY | `test_guard_hook_quoting_space_and_quote`: call `install_sdd_integration(empty_repo, portable=False)`; the test exercises the baked path with a hostile venv path, and the venv now lies inside `empty_repo` (`tmp_path`) so the project-venv rung would otherwise pick the bare form. `sdd_status(empty_repo)` takes no `portable` argument and classifies the installed form, so it needs no change |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
import os, sys  # portability.py already imports sys (:6); add os and `from pathlib import Path`
from parrot.launcher import managed_launcher_on_path  # verified: packages/ai-parrot/src/parrot/mcp/portability.py:9
from parrot.mcp import portability  # tests — monkeypatch target, as test_portable_mode_parity.py:141 does
from parrot.sdd import installer   # tests — verified: test_installer_coder_gate.py:9
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/mcp/portability.py
PortableReason = Literal["explicit", "sticky", "launcher", "baked-fallback"]  # line 11
class PortableDecision: portable: bool; reason: PortableReason; note: str | None  # line 15 (frozen dataclass)
BAKED_NOTE_TEMPLATE: str = ("note: host config baked to absolute paths ({prefix}); install the global launcher " "(install-parrot.sh --global) and re-run with --portable to commit a machine-independent config")  # lines 23-26
def resolve_portable_mode(explicit: bool | None, *, current: bool | None) -> PortableDecision:  # line 29
    # :31-36 explicit → sticky → launcher; :37 `return PortableDecision(False, "baked-fallback", BAKED_NOTE_TEMPLATE.format(prefix=sys.prefix))`

# packages/ai-parrot/src/parrot/launcher.py:32 — pattern to copy (do not import for this purpose)
def is_managed(prefix: str | None = None, *, env=None) -> bool:
    managed = os.path.realpath(parrot_home(env) / "venv"); current = os.path.realpath(prefix or sys.prefix)
    return current == managed or current.startswith(managed + os.sep)

# packages/ai-parrot/src/parrot/sdd/installer.py
def guard_hook_command(*, portable: bool | None) -> tuple[str, Literal["bare", "baked"]]:  # :352; launcher test at :361
def dangerous_hook_command(*, portable: bool | None) -> ...:  # :376 → `guard, form = guard_hook_command(portable=portable)` :378
def agy_hook_command(*, portable: bool | None) -> ...:        # :697 → same call at :699
# callers with `root` in scope: _install_dangerous_guard(root, …) :421 → call :436;
# _install_agy_permission_hook(root, …) :874 → call :884; install_sdd_integration :1803 → call :1875;
# sdd_status(root) :2325 → `guard_hook_command(portable=None)[0]` :2342
```

### Does NOT Exist
- ~~`project_venv_active`~~: this task adds it. Do not import `parrot.self_.doctor`
  (`project_runtime` checks no repository containment and is heavy).
- ~~A `root` parameter on any of the four functions today~~: this task adds it, keyword-only,
  default `None`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/mcp/portability.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/codex/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/google/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/installer.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer_coder_gate.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_installer.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/mcp/portability.py#resolve_portable_mode",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#guard_hook_command",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#dangerous_hook_command",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#agy_hook_command",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#install_sdd_integration",
    "sym:packages/ai-parrot/src/parrot/sdd/installer.py#sdd_status"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The new rung comes after the launcher rung: every existing truth-table row of
  `test_resolve_portable_mode_truth_table` keeps its result and reason (AC1).
- `project_venv_active` never raises; on `OSError` it returns `False`.
- An explicit `portable=False` still bakes.

---

## Implementation Blueprint

### Steps (in order)
1. Add the predicate, the reason and the rung in `portability.py`, and replace the note. *Why*:
   one decision point serves every host installer.
2. Add `root` to the three hook-command functions, and pass it from the four installer.py
   callers and the two forwarding calls. *Why*: the SDD installer decides the guard form on
   its own path.
3. Pass `root=root` in the six host-installer calls. *Why*: AC2.
4. Add the tests and run the Validation Commands; then file the follow-up ledger issue (AC10).

### `packages/ai-parrot/src/parrot/mcp/portability.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'PortableReason = Literal["explicit", "sticky", "launcher", "baked-fallback"]' portability.py)
# REPLACE line 11 with:
PortableReason = Literal["explicit", "sticky", "launcher", "project-venv", "baked-fallback"]

# REPLACE BAKED_NOTE_TEMPLATE (lines 23-26; anchor `    "note: host config baked to absolute paths ({prefix}); install the global launcher "`, occurrences 1) with:
BAKED_NOTE_TEMPLATE: str = (
    "note: host config baked to absolute paths ({prefix}); to commit a machine-independent config, re-run with "
    "--portable (with this repository's venv active, or with the global launcher on PATH)"
)


def project_venv_active(root: Path | None) -> bool:
    """Whether the running interpreter's venv (``sys.prefix``) lives inside ``root`` — a repo-only install.

    ``False`` for ``root=None``; never raises (an OSError while resolving paths returns False).
    """
    if root is None:
        return False
    try:
        base = os.path.realpath(root)
        current = os.path.realpath(sys.prefix)
    except OSError:
        return False
    return current == base or current.startswith(base + os.sep)

# REPLACE the signature at line 29 and add the rung before line 37:
def resolve_portable_mode(explicit: bool | None, *, current: bool | None, root: Path | None = None) -> PortableDecision:
    """Resolve explicit, sticky, launcher, project-venv and baked-fallback choices in that order."""
    # … lines 31-36 unchanged …
    if project_venv_active(root):
        return PortableDecision(True, "project-venv", None)
    return PortableDecision(False, "baked-fallback", BAKED_NOTE_TEMPLATE.format(prefix=sys.prefix))
```
**Why this shape**: the containment test copies `launcher.is_managed` so both agree on
symlinked paths. `import os` and `from pathlib import Path` are added to the module's imports.

### `packages/ai-parrot/src/parrot/sdd/installer.py` (MODIFY)
```python
# :352 (occurrences 1) — signature + rule:
def guard_hook_command(*, portable: bool | None, root: Path | None = None) -> tuple[str, Literal["bare", "baked"]]:
# :361 (occurrences 1) REPLACE `    if portable is None and managed_launcher_on_path():` with:
    if portable is None and (managed_launcher_on_path() or project_venv_active(root)):
# FILL IN: update the docstring (:353-358) to the spec skeleton wording; import project_venv_active from
#   parrot.mcp.portability next to the existing managed_launcher_on_path import — bounded by AC2
# :376 and :697 — add `, root: Path | None = None` to dangerous_hook_command and agy_hook_command; their inner
#   `guard, form = guard_hook_command(portable=portable)` (occurrences 2: :378 in dangerous, :699 in agy) becomes
#   `guard, form = guard_hook_command(portable=portable, root=root)`
# :436 `    command, form = dangerous_hook_command(portable=portable)` → add `, root=root`
# :884 `    command, form = agy_hook_command(portable=portable)` → add `, root=root`
# :1875 `    hook, form = guard_hook_command(portable=portable)` → add `, root=root`
# :2342 `guard_hook_command(portable=None)[0]` → `guard_hook_command(portable=None, root=root)[0]`
```
**Why**: the SDD installer has its own form decision. Without `root` it would still bake in a
project venv.

### Host installers (MODIFY)
```python
# codex/installer.py :300 and :601 (occurrences 2 — change both), claude_code/installer.py :864 and :1411 (2 — both):
    decision = resolve_portable_mode(portable, current=_current_portable_mode(root), root=root)
# google/installer.py :311 and :565 (1 each, different second argument): add `, root=root` before the closing paren.
```

### Tests (MODIFY)
```python
# test_portable_mode_parity.py — append after test_resolve_portable_mode_truth_table (:175):
def test_project_venv_active(tmp_path, monkeypatch):
    """sys.prefix inside root → True; outside → False; root None → False."""
    # FILL IN: monkeypatch.setattr(portability.sys, "prefix", str(tmp_path / ".venv")) … — bounded by AC1


def test_resolve_portable_mode_project_venv_rung(tmp_path, monkeypatch):
    """Launcher off + project venv → (True, "project-venv", None); launcher on → "launcher"; venv off → baked with the new note."""
    # FILL IN: bounded by AC1, AC3

# test_installer_coder_gate.py — append after test_commands_bare_and_baked (:20-28):
def test_guard_hook_command_bare_in_project_venv(tmp_path, monkeypatch):
    """portable=None, launcher off, root containing sys.prefix → bare; portable=False → baked."""
    # FILL IN: monkeypatch installer.managed_launcher_on_path → False and sys.prefix → tmp_path/".venv" — bounded by AC2
```

### FILL IN checklist
- [ ] installer.py: docstring and import; bounded by AC2
- [ ] the three test bodies; bounded by AC1–AC3

---

## Acceptance Criteria

- [ ] Spec AC1, AC2 and AC3 hold; the existing truth-table rows are unchanged.
- [ ] The follow-up ledger issue for the baked-file listing is filed (AC10), and its id is in
      the Completion Note.
- [ ] `ruff check` is clean on every changed Python file.

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_portable_mode_parity.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer_coder_gate.py -q`

---

## Test Specification

See spec §4 Unit Tests, M1 rows.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug sdd-installer-fixes --feature-id FEAT-1043`).
2. Re-run each blueprint `grep -c`; on a count of 0, stop and report drift.
3. Set `in-progress` in `sdd/tasks/index/sdd-installer-fixes.json`; commit only that file.
4. Implement, complete every FILL IN, run the Validation Commands and `ruff check`.
5. Commit only this task's files; file the AC10 follow-up issue; close with `parrot sdd task close TASK-6562 sdd-installer-fixes verified`.

---

## Completion Note


- Task: TASK-6562
- Feature: sdd-installer-fixes
- Implementation SHA: 87a4a02c15d62ea7a55ad458e7c3d877d09cbe61
- Closed at (UTC): 2026-12-17T14:49:03+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| notes | Host-approved scope extension: packages/ai-parrot/tests/sdd/test_installer.py (test_guard_hook_quoting_space_and_quote now uses portable=False). Merge-tier validation: only the 3 baseline reds owned by TASK-6560. AC10 follow-up ledger issue (baked installs should list the tracked files they changed) is filed by the orchestrator. |
| seat_summary | Seat: opus · Backend: native · Model: opus · Attempts: 2 (attempt 1 rejected by the engine only because ruff was missing; attempt 2 merged) · Duration: n/a · Tokens: n/a |
