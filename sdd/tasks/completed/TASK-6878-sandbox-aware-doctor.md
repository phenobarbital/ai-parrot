# TASK-6878: doctor skips host checks inside Claude Code's sandbox

**Feature**: FEAT-1094 — finalize_task and doctor fixes (fenced note heading, empty diff, sandbox-aware checks)
**Spec**: `sdd/specs/scripts-finalize-task-tech-debt-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3603141d1c6e`
**Discovered-from**: `issue:5c1d4a7c7342`

---

## Context

Spec §1 C and E, §2 M3. Inside Claude Code's native sandbox nested user namespaces are denied by design and `gh` cannot
reach the keyring, so doctor prints failures whose fixes loosen the host or ask for a new login.

---

## Scope

**Ladder**: R2 · reuses `DoctorCheck` (doctor.py:43) · est. 25 LOC

- Add `_inside_claude_sandbox` and `_sandbox_skipped`; use them in `check_bwrap_sandbox` and `_check_gh`.
- Make the post-install welcome show a skipped check instead of claiming success.
- Test the `ImportError` branch of `_check_ruff`.

**NOT in scope**: the gap strings (TASK-6879); sandbox detection through `/proc`; any wiki page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | two helpers, two branches |
| `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py` | MODIFY | skipped checks are not success |
| `packages/ai-parrot/tests/self_/test_doctor_sdd.py` | MODIFY | autouse fixture, two tests |
| `packages/ai-parrot/tests/knowledge/wiki/test_welcome.py` | MODIFY | one test |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` @ `783e72f14f`. Locate every edit by its anchor text, not by its line number.

### Verified Imports
```python
from parrot.self_.doctor import DoctorCheck, check_bwrap_sandbox  # welcome.py:8
# doctor.py already imports os, shutil, subprocess, sys
```

### Existing Signatures to Use
```python
# doctor.py
class DoctorCheck(BaseModel)  # :43 ; name, ok, detail="", fix="", informational=False
def check_bwrap_sandbox() -> list[DoctorCheck]  # :320 ; alias _check_bwrap_sandbox :389 stays the same object
def _check_gh() -> DoctorCheck  # :553
def _check_ruff() -> DoctorCheck  # :567 ; lazy `from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin`
# welcome.py
def build_welcome_markdown(actions: list[str], bwrap_checks: list[DoctorCheck], sandbox_mode: str | None) -> str
```

### Does NOT Exist
- ~~a Python helper that detects Claude Code's sandbox~~ — `worktree_environment.py:813` does it in generated shell only.
- ~~a `skipped` field on `DoctorCheck`~~ — a skip is `ok=True, informational=True`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/self_/doctor.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/self_/test_doctor_sdd.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_welcome.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#check_bwrap_sandbox",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_gh",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#_check_ruff",
    "sym:packages/ai-parrot/src/parrot/self_/doctor.py#DoctorCheck",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py#build_welcome_markdown",
    "sym:packages/ai-parrot/tests/self_/test_doctor_sdd.py#ready_repo"
  ]
}
```

---

## Implementation Notes

- You probably run inside that sandbox yourself: `SANDBOX_RUNTIME=1` is set for your tests. The autouse fixture is what
  keeps the existing bwrap and `gh` tests about the host path.
- A missing `bwrap` is still a failure inside the sandbox: the skip comes after the presence check.
- `gh auth status` still runs; only its failure is skipped, because a token in the environment makes it work.

---

## Implementation Blueprint

### Steps (in order)
1. Add the helpers and both branches in `doctor.py`.
2. Update `welcome.py` — *why*: it prints success whenever nothing failed, and a skipped check does not fail.
3. Add the fixture first, then the tests.

### `packages/ai-parrot/src/parrot/self_/doctor.py` (MODIFY)
```python
# occurrences: 1 — insert above `def check_bwrap_sandbox() -> list[DoctorCheck]:` (:320)
def _inside_claude_sandbox() -> bool:
    """Whether this process runs inside Claude Code's native sandbox (``SANDBOX_RUNTIME=1``, issue:3603141d1c6e)."""
    return os.environ.get("SANDBOX_RUNTIME") == "1"


def _sandbox_skipped(name: str) -> DoctorCheck:
    """An informational pass for a check whose result would describe the sandbox and not the host."""
    return DoctorCheck(
        name=name,
        ok=True,
        informational=True,
        detail="skipped: inside Claude Code's sandbox, run doctor from a host terminal",
    )

# occurrences: 1 — insert below `checks.append(DoctorCheck(name="sdd: bwrap", ok=True, detail=f"bwrap found at {bwrap}"))` (:338)
    if _inside_claude_sandbox():  # nested user namespaces are denied in there by design
        checks.append(_sandbox_skipped("sdd: bwrap nested userns"))
        return checks

# occurrences: 1 — insert below `ok = auth.returncode == 0` (:562)
    if not ok and _inside_claude_sandbox():  # the keyring and api.github.com may be unreachable in there
        return _sandbox_skipped("sdd: gh")
```
**Why**: the detail text is fixed by the spec; the welcome and the tests match its `skipped:` prefix.

### `packages/ai-parrot/src/parrot/knowledge/wiki/claude_code/welcome.py` (MODIFY)
```python
# occurrences: 1 — REPLACES the `if not failures:` branch that holds `lines.extend(["✅ nested Bubblewrap works", ""])` (:58-59)
        skipped = [check for check in bwrap_checks if check.ok and check.informational]
        if not failures and skipped:
            lines.extend([*(f"- {check.name}: {check.detail}" for check in skipped), ""])
        elif not failures:
            lines.extend(["✅ nested Bubblewrap works", ""])
```
**Why**: the `else:` branch with the OS fixes stays as it is.

### `packages/ai-parrot/tests/self_/test_doctor_sdd.py` (MODIFY)
```python
# insert above `@pytest.fixture` / `def ready_repo(` (:30-31)
@pytest.fixture(autouse=True)
def _host_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests describe the host path even when they run inside Claude Code's sandbox."""
    monkeypatch.delenv("SANDBOX_RUNTIME", raising=False)
```
**Why**: see Implementation Notes.

### FILL IN checklist
- [ ] the three test bodies; bounded by the Test Specification.

---

## Acceptance Criteria

- [ ] AC1 Sandboxed with `bwrap` present: no probe runs and `sdd: bwrap nested userns` is an informational pass whose
      detail starts with `skipped:`; a missing `bwrap` still fails.
- [ ] AC2 Sandboxed: a failed `gh auth status` is an informational pass, a successful one stays `gh authenticated`;
      outside the sandbox nothing changes.
- [ ] AC3 The welcome does not print "nested Bubblewrap works" when a check was skipped.
- [ ] AC4 The `ImportError` branch of `_check_ruff` is tested.
- [ ] The Validation Commands pass and `ruff check` is clean on the changed files.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/self_/test_doctor_sdd.py -q`
- `pytest packages/ai-parrot/tests/self_/test_doctor_bwrap_public.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_welcome.py -q`

---

## Test Specification

- `test_doctor_inside_claude_sandbox_skips_host_checks`: set `SANDBOX_RUNTIME=1`, platform `linux`, fake
  `doctor.shutil.which`, and a `doctor.subprocess.run` that fails the test for `bwrap` and returns 1, then 0, for `gh`.
  Also cover `which` returning None for `bwrap`.
- `test_ruff_check_without_sdd_coder_is_informational`:
  `monkeypatch.setitem(sys.modules, "parrot.flows.dev_loop.sdd_coder.lint", None)` makes the lazy import raise.
- `test_render_welcome_skipped_check` in `test_welcome.py`: the detail is shown, the success line and the fixes are not.

---

## Agent Instructions

1. Work in the feature worktree; run tests with `PYTHONPATH=packages/ai-parrot/src`.
2. Verify the Codebase Contract, then implement from the Blueprint; change only the listed files.
3. Commit the code, then close the task as `docs/sdd/WORKFLOW.md` describes.
4. Fill in the note below.

---

## Completion Note

- Task: TASK-6878
- Feature: scripts-finalize-task-tech-debt-2
- Implementation SHA: 292cb7770170d274b39902adff3e79cecc9b39f2
- Closed at (UTC): 2026-12-29T13:26:04+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: gpt-6.2-sol · Backend: codex · Model: gpt-6.2-sol · Attempts: 1 · Duration: 344.1s · Tokens: n/a |
