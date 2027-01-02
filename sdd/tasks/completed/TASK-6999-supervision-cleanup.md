# TASK-6999: Supervision cleanup — public JSON writer, open gate, brief key lookup

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: low
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6998
**Assigned-to**: unassigned
**Discovered-from**: `issue:55dd4a3ca03e`

---

## Context

`issue:55dd4a3ca03e` lists three cleanup items in
`packages/ai-parrot/src/parrot/sdd/scripts/supervision.py`. Implements spec §2 item 6 and §3 Module 5.

1. `supervision._save_state` imports the private `worker_notification._write`. Make it public as
   `write_json`.
2. `_HOST_SUSPEND_ENABLED = True` and `_DRY_RUN_REQUIRED` are a gate that can no longer close (it
   was opened after the operator's dry run passed on 2026-12-31). Remove the two constants and
   their two checks. Behaviour does not change.
3. `_brief_indexes` finds a brief's `key` with the `_BRIEF_KEY` regex while
   `brief_meta.parse_brief` exists. Decision (spec §8): **keep the regex** and record why in a
   comment. No behaviour change.

---

## Scope

**Ladder**: R6 · reuses the MODIFY rows `worker_notification.py:71`, `supervision.py:94` and `supervision.py:62` of spec §6 Edit Sites · est. 6 LOC

- Rename `worker_notification._write` to `write_json` (definition, two internal callers, one import in `supervision.py`).
- Remove `_HOST_SUSPEND_ENABLED`, `_DRY_RUN_REQUIRED`, the check in `watch` and the check in `main`.
- Add the comment above `_BRIEF_KEY`.
- Tests: replace `test_supervision_main_requires_host_dry_run`, add `test_supervision_has_no_suspend_gate`, delete two `monkeypatch.setattr(supervision, "_HOST_SUSPEND_ENABLED", True)` lines.

**NOT in scope**:
- Any alias `_write = write_json` (no other caller exists; do not keep one).
- `brief_meta.py` — not touched, and `supervision.py` must not import it.
- `worker_notification._read`, `_regular`, `_cache` — they stay private.
- The wiki page (TASK-7002 owns it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py` | MODIFY | `_write` → `write_json` (definition + 2 callers) |
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Import/call of `write_json`; gate removed; comment above `_BRIEF_KEY` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Gate test replaced, one test added, two lines deleted |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`; earlier tasks of this feature shift them slightly.

### Verified Imports
```python
from parrot.sdd.scripts.worker_notification import _write  # verified: packages/ai-parrot/src/parrot/sdd/scripts/supervision.py:910 (inside _save_state)
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py
def _write(path: Path, document: Mapping[str, object]) -> bool:  # line 71
    """Atomically replace a JSON state file with mode 0600."""
#   line 200:     if not _write(cache / "notify-context.json", context):
#   line 238:     if not _write(cache / "notify-complete.json", receipt):
# These three lines are the only occurrences of `_write` in the file, and no test names it.

# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
_BRIEF_KEY = re.compile(r"^key:[ \t]*[\"']?([^\s\"']+)", re.MULTILINE)  # line 62
# lines 93-95:
# # Gate for the real suspend; enabled after the operator's AC24 dry run passed (2026-12-31).
# _HOST_SUSPEND_ENABLED = True
# _DRY_RUN_REQUIRED = "host suspension is disabled pending dry-run verification; use arm --dry-run"
def _brief_indexes(worktree: Path, branch: str) -> list[tuple[str, Path]]:  # line 550
def _save_state(directory: Path, state: dict[str, object], wall_clock: Callable[[], float]) -> None:  # line 904
    # line 910:     from parrot.sdd.scripts.worker_notification import _write
    # line 913:     if not _write(directory / _STATE_NAME, state):
def watch(*, quiet_minutes, grace_seconds, dry_run, run, clock=..., wall_clock=..., sleep=..., proc_root=..., env=None) -> int:  # line 1750
    # lines 1763-1765 (first statements of the body):
    #     if not dry_run and run is _run and not _HOST_SUSPEND_ENABLED:
    #         _complain(_DRY_RUN_REQUIRED)
    #         return 2
def main(argv: Sequence[str] | None = None) -> int:  # line 1796
    # lines 1816-1821:
    #         reason = _duration_error(args.quiet_minutes, args.grace_seconds)
    #         if reason is None and not args.dry_run and not _HOST_SUSPEND_ENABLED:
    #             reason = _DRY_RUN_REQUIRED
    #         if reason is not None:
    #             _complain(reason)
    #             return 2

# packages/ai-parrot/src/parrot/sdd/scripts/brief_meta.py  (read only — explains the comment)
def parse_brief(doc_path: Path, *, config: SddConfig | None = None) -> BriefMeta:  # line 184
    # config=None -> load_sdd_config(), which resolves the repository from the current directory

# packages/ai-parrot/tests/sdd/test_supervision.py
class FakeRun:  # line 13 — .calls records every argv
#   line 1670:     monkeypatch.setattr(supervision, "_HOST_SUSPEND_ENABLED", True)   (in test_watch_dispatch_releases_lock_before_waiting)
def test_supervision_main_requires_host_dry_run(monkeypatch: pytest.MonkeyPatch) -> None:  # line 1717 (no decorator), 10 lines long
#   line 1735:     monkeypatch.setattr(supervision, "_HOST_SUSPEND_ENABLED", True)   (in test_host_guard_refuses_real_processes)
def test_worker_report_brief_index_fallback(...)  # line 680 — its `write_brief` helper writes a frontmatter with only
    # kind, slug and key, which BriefMeta would reject: this existing test is the proof that the lookup is lenient
```

### Does NOT Exist
- ~~`worker_notification.write_json`~~ — this task creates it by renaming `_write`
- ~~`worker_notification.write_state` / `atomic_write_json`~~ — the new name is exactly `write_json`
- ~~`brief_meta.parse_brief_key` / a lenient brief parser~~ — only `parse_brief`, which validates the whole `BriefMeta`
- ~~an environment variable or config key that disables real suspension~~ — there is none and this task adds none
- ~~other users of `_HOST_SUSPEND_ENABLED`~~ — only `supervision.py` (lines 94, 1763, 1817) and the three test lines above

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/scripts/supervision.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_supervision.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py#_write",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_save_state",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#watch",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#main",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_brief_indexes"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- After the edit, `grep -n "_write\b" packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py` and
  `grep -n "_HOST_SUSPEND_ENABLED\|_DRY_RUN_REQUIRED" packages/ai-parrot/src/parrot/sdd/scripts/supervision.py packages/ai-parrot/tests/sdd/test_supervision.py`
  must both print nothing.
- `main` keeps rejecting an invalid duration before it calls `_arm` or `watch`.
- `watch` keeps its signature; only its first three body lines go.

### References in Codebase
- `packages/ai-parrot/tests/sdd/test_worker_notification.py` — exercises the two receipt writers that call the renamed function

---

## Implementation Blueprint

### Steps (in order)
1. Rename in `worker_notification.py`, then in `supervision._save_state` — *why*: one atomic rename, no alias.
2. Remove the gate (constants, then the two checks).
3. Add the comment above `_BRIEF_KEY`.
4. Update the tests; run both Validation Commands and `ruff check` on the three files.

### `packages/ai-parrot/src/parrot/sdd/scripts/worker_notification.py` (MODIFY)
```python
# occurrences: 1 — REPLACE `def _write(path: Path, document: Mapping[str, object]) -> bool:` and its docstring with:
def write_json(path: Path, document: Mapping[str, object]) -> bool:
    """Atomically replace a JSON state file with mode 0600; return False when it cannot be written."""

# occurrences: 1 each — REPLACE
#     if not _write(cache / "notify-context.json", context):
#     if not _write(cache / "notify-complete.json", receipt):
# with
    if not write_json(cache / "notify-context.json", context):
    if not write_json(cache / "notify-complete.json", receipt):
```

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# In _save_state — REPLACE the import and the call:
    from parrot.sdd.scripts.worker_notification import write_json
    ...
    if not write_json(directory / _STATE_NAME, state):

# DELETE lines 93-95 (the comment line and both constants):
# # Gate for the real suspend; enabled after the operator's AC24 dry run passed (2026-12-31).
# _HOST_SUSPEND_ENABLED = True
# _DRY_RUN_REQUIRED = "host suspension is disabled pending dry-run verification; use arm --dry-run"

# In watch — DELETE:
#     if not dry_run and run is _run and not _HOST_SUSPEND_ENABLED:
#         _complain(_DRY_RUN_REQUIRED)
#         return 2

# In main — DELETE:
#         if reason is None and not args.dry_run and not _HOST_SUSPEND_ENABLED:
#             reason = _DRY_RUN_REQUIRED

# BEFORE `_BRIEF_KEY = re.compile(...)` (line 62) insert:
# The brief key is read with a regex on purpose, not with brief_meta.parse_brief. The watcher runs
# with the state directory as its working directory and reports workers of any repository, while
# parse_brief validates base_branch against the SDD configuration of the current repository and
# imports yaml, pydantic and the ledger models. The report needs only ``key``.
```
The `...` in the `_save_state` block stands for the existing `state["updated_at"] = …` line, which stays as it is.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# DELETE both lines `    monkeypatch.setattr(supervision, "_HOST_SUSPEND_ENABLED", True)` (occurrences: 2).

# REPLACE the whole function `test_supervision_main_requires_host_dry_run` with:
def test_supervision_main_rejects_bad_durations_before_any_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """An invalid duration exits 2 on both launch verbs without reaching the host runner."""
    run = FakeRun()
    monkeypatch.setattr(supervision, "_run", run)
    assert supervision.main(["arm", "--quiet-minutes", "nan"]) == 2
    assert supervision.main(["arm", "--dry-run", "--quiet-minutes", "nan"]) == 2
    assert supervision.main(["watch", "--quiet-minutes", "nan", "--grace-seconds", "120"]) == 2
    assert run.calls == []


def test_supervision_has_no_suspend_gate() -> None:
    """The always-open gate is gone and the JSON writer is public (issue:55dd4a3ca03e)."""
    from parrot.sdd.scripts import worker_notification

    assert not hasattr(supervision, "_HOST_SUSPEND_ENABLED")
    assert not hasattr(supervision, "_DRY_RUN_REQUIRED")
    assert callable(worker_notification.write_json)
    assert not hasattr(worker_notification, "_write")
```

---

## Acceptance Criteria

Covers: AC8, AC9, AC10, AC16

- [ ] `worker_notification.write_json` exists; no `_write` remains in that module or in `supervision.py`
- [ ] `_HOST_SUSPEND_ENABLED` and `_DRY_RUN_REQUIRED` appear nowhere in `supervision.py` or `test_supervision.py`
- [ ] The comment above `_BRIEF_KEY` says why `parse_brief` is not used; `supervision.py` does not import `brief_meta`
- [ ] `test_worker_report_brief_index_fallback` passes unchanged
- [ ] No new public symbol other than `write_json`
- [ ] `ruff check` is clean on the three files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_worker_notification.py -q`

---

## Test Specification

The two blueprint tests, the whole of `test_supervision.py`, and `test_worker_notification.py`
(receipts still write through the renamed function).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6998 must be `done` in the index
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6999 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6999
- Feature: scripts-supervision-fixes
- Implementation SHA: b5a85c3eca7e1afd24423f35de57765078ea316b
- Closed at (UTC): 2027-01-01T02:41:02+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 70s · Tokens: 80028 |
