# TASK-6102: Contain candidate scoring with Bubblewrap

**Feature**: FEAT-964 - Amazon Ergo code seat
**Spec**: `sdd/specs/amazon-ergo-code-seat.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M
**Depends-on**: TASK-6051
**Discovered-from**: `issue:b36dd84c7401`

## Context

Scoring runs arbitrary candidate Python on the host. An environment snapshot does
not prevent reads of project settings, and the pinned shim imports real parrot
packages that reload configuration. The user approved the M4 security amendment
on 2026-12-05. Implement that amendment without changing model-generation arms.

## Scope

**Ladder**: R7 · reuses M4's materialization, scoring and CLI, plus installed
Bubblewrap and stdlib subprocess facilities · est. 170 new non-test LOC.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `benchmarks/coder_seat_compare/score.py` | MODIFY | Allowlist sandbox runtime and fail-closed scoring |
| `benchmarks/coder_seat_compare/task.py` | MODIFY | Synthetic package shim, no project imports |
| `benchmarks/coder_seat_compare/__main__.py` | MODIFY | State scoring prerequisite and scope |
| `tests/benchmarks/test_coder_seat_compare.py` | MODIFY | Real containment and failure-path regressions |

## Codebase Contract

Verified against the parent worktree at a2587d6023707d92f3799adb4746a173734c61f4.

### Verified Imports

- stdlib: pathlib.Path, subprocess, sys, sysconfig, os, signal, stat,
  shutil, tempfile, importlib.util, types, difflib, xml.etree.ElementTree.
- `benchmarks.coder_seat_compare.models.Score` exists with tests_passed,
  tests_total, lint_clean, changed_lines and deterministic_pass.
- pytest and its installed dependencies pluggy, packaging, iniconfig and pygments,
  including pytest's installed `py.py` compatibility shim.
- `/usr/bin/bwrap` supports --unshare-all, --clearenv, --ro-bind, --cap-drop,
  --new-session and --die-with-parent. No installation is required.

### Existing Signatures

```python
def score_candidate(arm: str, candidate: Path, pristine_tests: Path) -> Score:
def _junit_counts(junit: Path) -> tuple[int, int, int, int] | None:
def _run_ruff(work: Path) -> bool:
def materialize(repo_root: Path, workdir: Path) -> str:
```

### Does NOT Exist

- No scoring sandbox or safe host fallback exists.
- A read-only bind of the host root is not containment against secret reads.
- The model arms are not made safe by sandboxing only their final scoring.

## Complexity Contract

```json
{"schema_version":1,"targets":[{"path":"benchmarks/coder_seat_compare/score.py","action":"MODIFY"},{"path":"benchmarks/coder_seat_compare/task.py","action":"MODIFY"},{"path":"benchmarks/coder_seat_compare/__main__.py","action":"MODIFY"},{"path":"tests/benchmarks/test_coder_seat_compare.py","action":"MODIFY"}],"contract_symbols":["sym:benchmarks/coder_seat_compare/score.py#score_candidate","sym:benchmarks/coder_seat_compare/task.py#materialize"]}
```

## Implementation Blueprint

1. Keep the public scoring API and construct a minimal runtime in score.py.
   Launch only Bubblewrap, disable Python site startup and plugin autoload,
   clear inherited environment, isolate namespaces, bind inputs read-only,
   and bound execution. Raise RuntimeError for unavailable containment.
2. Replace the shim import with synthetic package namespaces so neither the
   scoring interpreter nor its imports need the shared venv/project tree.
3. Document prerequisites in CLI help and report limits.
4. Exercise real isolation with benign canary files and a local listener;
   stub only unavailable-sandbox cases. Keep reference and blanked checks.

```python
# score.py anchor (1 occurrence): def score_candidate(arm: str, candidate: Path, pristine_tests: Path) -> Score:
# Preserve signature; replace direct pytest subprocess with private sandbox runner.
# FILL IN: minimal mount/runtime set and result handling, bounded by AC1–AC5.
```

```python
# task.py anchor (1 occurrence): import parrot.clients.amazon as _amazon_pkg
# Replace inside _SHIM_CONFTEST; import types, create ModuleType package parents,
# set __path__ to [], and attach the candidate module to the synthetic parent.
# FILL IN: namespace creation, bounded by AC2.
```

```python
# __main__.py anchor (1 occurrence): _FIXED_LIMITS = [
# Add scoring containment prerequisite/limitations and parser description.
# FILL IN: wording bounded by AC6, never claim model-arm isolation.
```

```python
# tests/benchmarks/test_coder_seat_compare.py anchor (1 occurrence):
# def test_scoring_hides_later_environment_from_the_candidate(tmp_path, monkeypatch):
# Replace obsolete subprocess-env snapshot test with actual candidate assertions.
# FILL IN: AC1–AC6 regression bodies; assert real tests execute, not merely fail closed.
```

## Acceptance Criteria

- AC1: Real reference scores pass; blanked implementation fails with tests collected.
- AC2: Candidate cannot read/write a host canary, see inherited secrets or project
  settings, import real parrot configuration, or mutate scoring inputs.
- AC3: A host loopback listener cannot be reached from candidate code.
- AC4: Missing/unusable Bubblewrap fails closed before candidate host execution.
- AC5: Timeout cleans descendants, and symlinked JUnit results are not followed.
- AC6: CLI describes Linux/Bubblewrap prerequisite and explicitly retains arm limits.

## Validation Commands

- `pytest tests/benchmarks/test_coder_seat_compare.py -q --timeout=120`

## Agent Instructions

Use the shared venv with worktree PYTHONPATH. Store logs in the main checkout's
artifacts/logs/issue-b36dd84c7401/. Run Black and Ruff on scoped files. Do not
install dependencies, alter namespace policies, call live models, or execute a
candidate outside the sandbox. Finalize using structured completion evidence.

## Completion Note

- Task: TASK-6102
- Feature: amazon-ergo-code-seat
- Implementation SHA: 4156a2f1bb7a44c667c4f594084de246422fddee
- Closed at (UTC): 2026-12-05T01:50:38+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| issue | issue:b36dd84c7401 |
| limits | Model generation arms, forged-score resistance and resource quotas remain out of scope. |
| review | Independent review clean after two confirmed findings were fixed. |
| summary | Candidate scoring runs only in an allowlist Bubblewrap sandbox; shim avoids real parrot imports; missing containment fails closed. |
| tests | 22 targeted harness tests and 230 feature tests passed; live tests excluded. |
