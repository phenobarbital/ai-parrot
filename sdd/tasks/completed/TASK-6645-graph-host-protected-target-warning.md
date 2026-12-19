# TASK-6645: task graph warns about tasks that declare host-applied agent configuration

**Feature**: FEAT-1052 — finalize_task fixes (review lineage, host-applied paths, ruff for the merge gate)
**Spec**: `sdd/specs/scripts-finalize-task-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 1h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:2dbafd651d08`

---

## Context

Spec §1 B, §2 M2. `/sdd-task` generated FEAT-909 TASK-6541, a coder task whose only deliverable was `.claude/` text that no
coder seat may write (OS-denied to worker seats; `check_fidelity` refuses it at merge and at finalize as
`host_protected`). `check_task_graph.py` never looks at host protection, so nothing warns at decomposition.

---

## Scope

**Ladder**: R2 · reuses `is_protected_agent_config` (protected_paths.py:22), `Finding` (check_task_graph.py:83) · est. 15 LOC + tests

- `check_graph`: after the `exclusive-without-notes` block, one `host-protected-target` warning per task whose declared
  paths (`_Task.files`) include any path `is_protected_agent_config` flags, unless the task's `parallelism_notes`
  (`_Task.notes`) contain the word `host-applied` (case-insensitive). Message verbatim from spec §2 M2.
- Module docstring: one new bullet under "Warnings (exit 0)".
- Two new tests in `tests/sdd_scripts/test_check_task_graph.py`.

**NOT in scope**: making it an error; naming the warning in `.claude/commands/sdd-task.md` (host-applied text, deferred);
any other finding; `finalize_task.py` (TASK-6644).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | import, docstring bullet, `host-protected-target` loop |
| `tests/sdd_scripts/test_check_task_graph.py` | MODIFY | two tests appended |

---

## Codebase Contract (Anti-Hallucination)

> **CRITICAL**: verified against `origin/dev` @ `485704e511` (target files identical to `548a164d2d`). Use these exact
> names. Locate every edit by its anchor text.

### Verified Imports
```python
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config  # protected_paths.py:22 ; stdlib-only module
# Cheap at import time: parrot/flows/__init__.py imports nothing and parrot/flows/dev_loop/__init__.py resolves names
# lazily (PEP 562), so check_task_graph.py stays as light as its existing parrot.sdd.config import.
# check_task_graph.py already imports re (:64) and defines Finding (:83), _Task (:107).
# test_check_task_graph.py already imports (:8):
from scripts.sdd.check_task_graph import _load_contract, check_graph, main, module_of, parse_declared_files
```

### Existing Signatures to Use
```python
def is_protected_agent_config(path: str) -> bool  # protected_paths.py:22 ; True for .claude/agents|commands|hooks|skills|workflows/ and .claude/settings.json, .claude/settings.local.json ; False for .claude/rules/
class Finding(BaseModel)  # check_task_graph.py:83 ; level, code, tasks, message
class _Task(BaseModel)  # :107 ; notes: str = "" (:111, stripped parallelism_notes), files: dict[str, bool] (:113, path -> is CREATE)
def check_graph(index_path: Path, root: Path) -> GraphReport  # :551 ; tasks: dict[str, _Task] (:562) ; add = report.findings.append (:574)
    # exclusive-without-notes block :670-680, then "try:" :681 / test_command = load_sdd_config(root).test_command :682
# test helpers (tests/sdd_scripts/test_check_task_graph.py)
def _repo(tmp_path: Path, tasks: list[dict], header: dict | None = None) -> Path  # :24 ; task dict keys id, files {path: "CREATE"|"MODIFY"}, notes, parallel, depends_on, validation ; returns the index path
def _codes(report) -> list[str]  # :65 ; sorted finding codes
```

### Does NOT Exist
- ~~the `host-protected-target` code~~ — added by this task.
- ~~any host-protection check~~ in `check_task_graph.py` today (no `protected_paths` import, no `.claude/` string).
- ~~a `host_applied` flag~~ on index entries: suppression is by the `parallelism_notes` word only; do not add a field.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_check_task_graph.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#check_graph",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#Finding",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py#_Task",
    "sym:tests/sdd_scripts/test_check_task_graph.py#_repo"
  ]
}
```

---

## Implementation Notes

- **Baseline on dev**: `tests/sdd_scripts/test_check_task_graph.py` passes. It imports the repo-root shim
  `scripts.sdd.check_task_graph` over `parrot.sdd.scripts.check_task_graph`: run it from the worktree root.
- The suppression mirrors `possible-missing-dependency` (check_task_graph.py:645-649): a note that acknowledges the
  condition is the author's evidence, so the warning is not re-emitted on every run. TASK-6593 of FEAT-1050 is an example
  of a note that already says "host-applied".
- Iterate `tasks.items()` in insertion order, the same as the other per-task loops; one finding per task, listing every
  protected path in declaration order.
- A warning never changes the exit code (`main` exits 1 only on errors).

---

## Implementation Blueprint

### Steps (in order)
1. Import `is_protected_agent_config` — *why*: reuse the one list the merge gate and finalize enforce.
2. Add the docstring bullet — *why*: the module docstring is the catalogue of codes.
3. Add the loop — *why*: issue 2dbafd651d08 ("flag such tasks at decomposition").
4. Append the two tests and run the Validation Commands.

### `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'from parrot.sdd.config import SddConfigError, load_sdd_config' check_task_graph.py) - :70
# BEFORE it:
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config
# occurrences: 1 (verified: grep -cF 'absent from the ``test_contract`` operands (FEAT-699).' check_task_graph.py) - :54
# AFTER it (still inside "Warnings (exit 0):", before the blank line and "Usage:"):
  * ``host-protected-target`` — a task declares host-applied agent configuration
    (``.claude/agents|commands|hooks|skills|workflows/``, ``.claude/settings*.json``) that no
    coder seat may write and finalize refuses, and its ``parallelism_notes`` do not say
    ``host-applied`` (issue:2dbafd651d08).
# occurrences: 1 (verified: grep -cF 'test_command = load_sdd_config(root).test_command' check_task_graph.py) - :682
# BEFORE the "    try:" line just above it (:681), i.e. after the exclusive-without-notes block (:670-680):
    for tid, task in tasks.items():
        protected = [path for path in task.files if is_protected_agent_config(path)]
        if protected and re.search(r"\bhost-applied\b", task.notes, re.I) is None:
            add(
                Finding(
                    level="warning",
                    code="host-protected-target",
                    tasks=[tid],
                    message=(
                        f"{tid} declares host-applied agent configuration ({', '.join(protected)}): no coder seat may "
                        "write it and finalize refuses a commit that changes it; apply that edit from the host, or say "
                        "host-applied in parallelism_notes and close the task from the host with parrot sdd task close"
                    ),
                )
            )
```

### `tests/sdd_scripts/test_check_task_graph.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -cF 'def test_directory_contract_operand_is_malformed(tmp_path):' test_check_task_graph.py) - :494 (last test, ends at :503)
# AFTER the end of the file, two blank lines, then:
def test_host_protected_target_is_warned(tmp_path):
    """issue:2dbafd651d08: a task declaring host-applied agent configuration is flagged at decomposition."""
    index = _repo(tmp_path, [{"id": "TASK-1", "files": {".claude/commands/x.md": "MODIFY", "src/a.py": "MODIFY"}}])
    report = check_graph(index, tmp_path)
    found = [f for f in report.findings if f.code == "host-protected-target"]
    # FILL IN: exactly one finding, level "warning", tasks == ["TASK-1"], ".claude/commands/x.md" in its message and
    #          "src/a.py" not; it adds no error-level finding — bounded by AC-1, AC-3


def test_host_protected_target_silenced_by_host_applied_note(tmp_path):
    """A host-applied note acknowledges the target; .claude/rules/ is not agent configuration."""
    # FILL IN: same task with "notes": "host-applied: the host applies .claude/commands/x.md" → no
    #          host-protected-target; a task declaring only ".claude/rules/x.md" → none either — bounded by AC-2
```

### FILL IN checklist
- [ ] warning assertions — bounded by AC-1, AC-3
- [ ] suppression and non-protected-path cases — bounded by AC-2

---

## Acceptance Criteria

- [ ] AC-1 A task declaring a path `is_protected_agent_config` flags gets one `host-protected-target` warning naming every
      such path and no other path (`test_host_protected_target_is_warned` passes, and fails on dev).
- [ ] AC-2 No such warning when the task's `parallelism_notes` contain `host-applied` (any case), or when its paths are
      not agent configuration (e.g. `.claude/rules/x.md`) (`test_host_protected_target_silenced_by_host_applied_note`).
- [ ] AC-3 The finding is a warning: `report.errors` and the CLI exit code are unchanged by it.
- [ ] AC-4 The module docstring lists `host-protected-target` under "Warnings (exit 0)".
- [ ] AC-5 The Validation Commands pass; `ruff check` is clean on both files; FEAT-1052's own index
      (`sdd/tasks/index/scripts-finalize-task-fixes.json`) still checks without a `host-protected-target` finding.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_check_task_graph.py -q`

---

## Test Specification

```python
# tests/sdd_scripts/test_check_task_graph.py
def test_host_protected_target_is_warned(tmp_path):
    """issue:2dbafd651d08: one warning naming the .claude/commands path. RED on dev (no such code)."""
def test_host_protected_target_silenced_by_host_applied_note(tmp_path):
    """host-applied note silences it; .claude/rules/ never warns. Green on dev (nothing emitted); guards over-matching."""
```

---

## Agent Instructions

1. In the feature worktree, check the per-spec index and read the approved spec. Verify dependencies and update stale contracts before editing.
2. Implement only the listed files, complete the bounded blueprint and verify acceptance. Record test evidence under artifacts/logs/.
3. Commit only task changes. Use `parrot sdd task finalize` with TaskCompletionEvidence and the exact implementation HEAD. Let the finalizer own the completion note and move.

## Completion Note


- Task: TASK-6645
- Feature: scripts-finalize-task-fixes
- Implementation SHA: fbe7f873d684ec695efcfbc70b3856c04ac7438c
- Closed at (UTC): 2026-12-19T10:26:12+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: kimi-k3 · Backend: nova · Model: us.moonshotai.kimi-k3 · Attempts: 1 · Duration: 74s · Tokens: 276968 in / 3572 out |
