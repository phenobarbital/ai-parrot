# TASK-6565: Replace inline python3 in /sdd-done, /sdd-start and /sdd-fix with parrot subcommands

**Feature**: FEAT-1043 — SDD installs that work in repositories other than ai-parrot
**Spec**: `sdd/specs/sdd-installer-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:5a4ab52d2495` (ledger, severity minor) — "Shipped SDD assets need python3 on PATH, which the global runtime does not provide"

---

## Context

Executed snippets in the shipped `/sdd-done` (the hook-context writer), `/sdd-start` (the
`task.started` event) and `/sdd-fix` (the actor token) run `python3`. A minimal or Node-only
host has none, and the managed runtime does not put it on PATH. This task implements spec
Module 4. Removing the `/sdd-start` snippet should also let `issue:0c9abe206d31` be closed by
its own lane; do not close it here.

---

## Scope

**Ladder**: R7 · reuses the heredoc bodies (`.claude/commands/sdd-done.md:207`, `.claude/commands/sdd-start.md:131`), `LedgerEvent` / `LedgerLog.append` / `find_shared_root`, the `VERBS` dispatch · est. 70 LOC

- Create `parrot/sdd/scripts/hook_context.py` and `parrot/sdd/scripts/task_started.py`, with
  the spec §3 M4 skeletons.
- Add the rows `closeout.context` and `task.started` to `VERBS` in `parrot/sdd/cli.py`.
- Add `Scenario` entries `hook_context` and `task_started` to
  `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py`.
- Create `tests/sdd_scripts/test_python_free_snippets.py` with the first two M4 tests
  (`test_hook_context_matches_heredoc_keys`, `test_task_started_is_best_effort`).
- **Instruction text is applied from the host, not by this task's coder.** A worker sandbox cannot
  write `.claude/commands/` (`protected_paths.py`).
  - `sdd-fix` (claude, agent, codex skill + mirrors): already applied, commit `8340331317`.
  - `sdd-done` and `sdd-start` (claude, agent + mirrors) and the third test
    `test_shipped_snippets_need_no_python3`: applied from the host **after** this task's code merges.
    They name `parrot sdd closeout context` / `parrot sdd task started`, and
    `test_installer.py::test_sdd_flow_in_foreign_repo` (in the feature's test contract) fails while a
    documented `(noun, verb)` pair is missing from `VERBS`.

**NOT in scope**: the `python3` mentions in `sdd-worker` (uuid, it already has a fallback) and
in `sdd/templates/task.md`; the `sdd-brief` copies (TASK-6566).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py` | CREATE | `build_context` + `main` |
| `packages/ai-parrot/src/parrot/sdd/scripts/task_started.py` | CREATE | `main` (best-effort event) |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Two `VERBS` rows |
| `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` | MODIFY | Two `Scenario` entries |
| `tests/sdd_scripts/test_python_free_snippets.py` | CREATE | Two tests (the host adds the third) |
| `.claude/commands/sdd-done.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `.agent/workflows/sdd-done.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `.claude/commands/sdd-start.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `.agent/workflows/sdd-start.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-start.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-start.md` | MODIFY | Applied from the host after the merge (`d7b4c2cdcc`); not a coder target |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.knowledge.wiki.ledger.events import LedgerEvent  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py:117
from parrot.knowledge.wiki.ledger.log import LedgerLog  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py:13 (append :28)
from parrot.knowledge.wiki.project import find_shared_root  # verified: packages/ai-parrot/src/parrot/knowledge/wiki/project.py:1602
```

### Existing Signatures to Use
```python
# Heredoc to port — .claude/commands/sdd-done.md:201-226 (write_hook_context); env in: FEAT_ID BRANCH BASE_BRANCH
#   WORKTREE_PATH SPEC_PATH TEST_REPORT_MD GATE_JSON PR_URL MERGE_SHA HOOK_ABORT_REASON DRY_RUN; out keys: feat_id,
#   spec_path, branch, base_branch, worktree, pr_url (None if ""), merge_sha (None if ""), test_report_md (file text
#   or None), e2e_gate (json or None), abort_reason (None if ""), dry_run (DRY_RUN == "1")
# Heredoc to port — .claude/commands/sdd-start.md:131-150: LedgerEvent(kind="task.started", subject=f"task:{task_id}",
#   actor="agent:sdd-start", payload={"feature": feature_slug}); ledger dir = (find_shared_root(Path.cwd()) or Path.cwd())
#   / ".parrot" / "ledger" (mkdir parents); LedgerLog(str(dir / "events.jsonl")).append(event); on any Exception print
#   "⚠️  task.started ledger emission skipped: {exc}" to stderr
# packages/ai-parrot/src/parrot/sdd/cli.py — VERBS "task" table :327-335 ("close" row :328); "closeout" :382-385 ("run" row :383)
# packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py:387 class Scenario(placeholders, prepare, expect_exit,
#   tools, stdin, expect_stdout, …); SCENARIOS dict :436; example "run_closeout_hooks" :497 with placeholders
#   {"$HOOKS_DIR": "<repo>/hooks"} and prepare=_seed_hook_context; the test requires a Scenario per documented helper (:772-773)
```

### Does NOT Exist
- ~~`parrot sdd run`~~: helpers are `VERBS` rows only.
- ~~`parrot sdd closeout context`~~, ~~`parrot sdd task started`~~: this task adds them.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/task_started.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/sdd/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_python_free_snippets.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/log.py#LedgerLog.append",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/project.py#find_shared_root"
  ]
}
```

---

## Implementation Blueprint

### Steps (in order)
1. Create the two scripts and the `VERBS` rows. *Why*: the `parrot` launcher runs them with the
   managed or project interpreter, never `python3` from PATH.
2. Add the two `Scenario` entries and the new test file (two tests); run the Validation Commands.
3. (Host, after this task's merge.) The `sdd-done` / `sdd-start` snippets are rewritten to call the two
   new verbs, `_assets/` is regenerated and `test_shipped_snippets_need_no_python3` is added. *Why*: the
   sources are protected, and the text may only name verbs that are already in `VERBS`.

### `packages/ai-parrot/src/parrot/sdd/scripts/hook_context.py` (CREATE)
```python
"""Write the /sdd-done closeout hook context JSON (FEAT-1043; replaces the inline python3 heredoc)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

_REQUIRED = ("FEAT_ID", "SPEC_PATH", "BRANCH", "BASE_BRANCH", "WORKTREE_PATH")


def build_context(env: Mapping[str, str]) -> dict[str, Any]:
    """Return the /sdd-done hook context: the keys of spec §2 Data Models, from the heredoc's env variables.

    Raises:
        KeyError: a required variable (FEAT_ID, SPEC_PATH, BRANCH, BASE_BRANCH, WORKTREE_PATH) is missing.
    """
    # FILL IN: port the heredoc at .claude/commands/sdd-done.md:208-225 exactly (_text, _gate, the 11 keys) — bounded by AC6


def main(argv: Sequence[str] | None = None) -> int:
    """``parrot sdd closeout context <out.json>``: write ``build_context(os.environ)``; 0, or 2 with ``ERROR:`` on a missing variable."""
    parser = argparse.ArgumentParser(prog="hook_context", description=__doc__)
    parser.add_argument("out", type=Path)
    args = parser.parse_args(argv)
    try:
        ctx = build_context(os.environ)
    except KeyError as exc:
        print(f"ERROR: missing environment variable {exc}", file=sys.stderr)
        return 2
    args.out.write_text(json.dumps(ctx), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

### `packages/ai-parrot/src/parrot/sdd/scripts/task_started.py` (CREATE)
```python
"""Record a best-effort ``task.started`` event in the shared SDD ledger (FEAT-1043; replaces the /sdd-start heredoc)."""
from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path


def main(argv: Sequence[str] | None = None) -> int:
    """``parrot sdd task started <TASK-ID> <feature-slug>``: best-effort task.started ledger event; always 0."""
    parser = argparse.ArgumentParser(prog="task_started", description=__doc__)
    parser.add_argument("task_id")
    parser.add_argument("feature_slug")
    args = parser.parse_args(argv)
    try:
        # FILL IN: port .claude/commands/sdd-start.md:136-148 (imports inside the try, same event, same ledger dir) — bounded by AC6
        pass
    except Exception as exc:  # noqa: BLE001 — ledger emission never blocks /sdd-start
        print(f"⚠️  task.started ledger emission skipped: {exc}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

### `packages/ai-parrot/src/parrot/sdd/cli.py` (MODIFY)
```python
# AFTER `        "close": ("close_task", (), "Close a task: move it to completed/ and stamp the per-spec index."),` (cli.py:328, occurrences 1)
        "started": ("task_started", (), "Record a best-effort task.started ledger event."),
# AFTER `        "run": ("run_closeout_hooks", (), "Dispatch /sdd-done closeout hooks."),` (cli.py:383, occurrences 1)
        "context": ("hook_context", (), "Write the /sdd-done closeout hook context JSON."),
```

### Asset sources (applied from the host — do not edit)
```bash
# sdd-fix: done (8340331317). After this task's merge the host replaces, in sdd-done (claude, agent):
#   `… DRY_RUN="${DRY_RUN:-}" python3 - "$HOOKS_DIR/context.json" <<'PY'` … `PY`
#   with `… DRY_RUN="${DRY_RUN:-}" parrot sdd closeout context "$HOOKS_DIR/context.json"`
# and in sdd-start (claude, agent): the `python3 - … <<'PYEOF' || true` … `PYEOF` block
#   with `parrot sdd task started "<TASK-NNN>" "<feature-slug>" || true`.
# So `closeout context` reads every variable from the environment and takes the output path as its only
# argument; `task started` takes exactly the two positional arguments.
```

### `packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py` (MODIFY)
```python
# Inside SCENARIOS (:436), next to "run_closeout_hooks" (:497):
    "hook_context": Scenario(  # FILL IN: placeholders {"$HOOKS_DIR": "<repo>/hooks"} and the env the documented line sets; expect_exit (0,) — bounded by AC6
    ),
    "task_started": Scenario(prepare=_seed_feature, expect_exit=(0,)),
```

### `tests/sdd_scripts/test_python_free_snippets.py` (CREATE)
```python
"""FEAT-1043 M4: the shipped /sdd-done, /sdd-start and /sdd-fix need no python3."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.sdd.scripts import hook_context, task_started


def test_hook_context_matches_heredoc_keys(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The 11 keys and their types; a missing FEAT_ID → main returns 2."""
    # FILL IN: bounded by AC6


def test_task_started_is_best_effort(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    """One task.started event in a tmp shared root; an unwritable root → exit 0 and a ⚠️ line."""
    # FILL IN: bounded by AC6


# test_shipped_snippets_need_no_python3 (AC7) is appended by the host together with the sdd-done /
# sdd-start text, after this task's merge — do not add it here.
```

### FILL IN checklist
- [ ] `hook_context.build_context`; bounded by AC6
- [ ] `task_started.main` body; bounded by AC6
- [ ] the `hook_context` Scenario; bounded by AC6
- [ ] the two test bodies; bounded by AC6

---

## Acceptance Criteria

- [ ] Spec AC6 holds; `check_asset_sync.py --check` passes.
- [ ] Spec AC7 holds once the host has applied the `sdd-done` / `sdd-start` text and the third test.
- [ ] `ruff check` is clean on the new and changed Python files.

## Validation Commands

- `pytest tests/sdd_scripts/test_python_free_snippets.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

(Run `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q` once before
closing. It builds a wheel, so it is not in the per-task loop.)

---

## Test Specification

See spec §4 Unit Tests, M4 rows.

---

## Agent Instructions

1. Work in the feature worktree; this task shares no file with TASK-6562..6564 or TASK-6566.
2. Re-run each `grep -c`; implement; run the Validation Commands. Do not touch `_assets/` or any `.claude/`, `.agent/`, `.agents/` file.
3. Commit only this task's files.
4. **After this task's merge, do not close it yet.** Stop and ask the host operator to apply the
   `sdd-done` / `sdd-start` text and `test_shipped_snippets_need_no_python3`. When that commit is on
   the feature branch, run the Validation Commands again (three tests now), then close with
   `parrot sdd task close TASK-6565 sdd-installer-fixes verified`.

---

## Completion Note

**Completed by**: sdd-worker (FEAT-1043, execution `bf14a8cd`, coder seat glm5) + host operator
**Date**: 2026-12-17
**Notes**:
- Code (coder): `3a09dd2316` + lint autofix `86f53b7539`, merged in `7b529c5cc9`. It adds
  `parrot/sdd/scripts/hook_context.py`, `parrot/sdd/scripts/task_started.py`, the `VERBS` rows
  `closeout context` and `task started`, the `hook_context` / `task_started` Scenarios, and the
  first two tests of `tests/sdd_scripts/test_python_free_snippets.py`.
- Instruction text (host, signed): `8340331317` (sdd-fix actor token via `od`, three sources +
  mirrors) and `d7b4c2cdcc` (sdd-done / sdd-start snippets → the two new verbs, two sources each +
  mirrors, plus `test_shipped_snippets_need_no_python3`). The sources are protected agent
  configuration (`protected_paths.py`), so no coder could write them.
- Validation at `d7b4c2cdcc`: the task's Validation Commands pass (`test_python_free_snippets.py`
  3 passed, `test_check_asset_sync.py` green); `check_asset_sync.py --check` and the audit with
  `nonexistent-cli` exit 0; `test_sdd_flow_in_foreign_repo` passes for every host. Review:
  `coder-review:349c41f8a4a005ca9c6a53d7`.
- Closed from the host with `parrot sdd task close … verified`, not with `parrot sdd task
  finalize`: `check_fidelity` refuses any diffed commit that touches `.claude/` agent
  configuration (`host_protected`, which the error message does not print), and the review was
  recorded at `d7b4c2cdcc`, which is not an ancestor of the coder commits.
- Wheel-only test (`test_wheel_only_foreign_repo.py`, run on the host; the sandbox cannot reach pypi.org): the new `hook_context` / `task_started` scenarios failed. The fix in `b02ff477df` adds a `Scenario.env` overlay and the `<TASK-NNN>` placeholder, and updates C25 to the AC2 bare hook. The file now passes (8 passed).

**Deviations from spec**: the instruction text was applied from the host instead of by the task's
coder (protected paths); the rows for those eight paths in "Files to Create / Modify" record that.
