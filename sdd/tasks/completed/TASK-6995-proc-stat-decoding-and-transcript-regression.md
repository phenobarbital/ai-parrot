# TASK-6995: Tolerant proc stat decoding and transcript-age regression test

**Feature**: FEAT-1108 — SDD worker supervision — ledger fixes (FEAT-1097 follow-up)
**Spec**: `sdd/specs/scripts-supervision-fixes.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:c12173930dcc`
**Discovered-from**: `issue:d69b31c31068`

---

## Context

Two ledger issues about what one poll reads. Implements spec §2 items 1–2 and §3 Module 1.

1. `issue:c12173930dcc` (present). `_start_ticks` and `_scan` in
   `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` call `read_text()` on
   `/proc/<pid>/stat`. A process name with invalid UTF-8 raises `UnicodeDecodeError`, every poll
   becomes `observation-failed` while that process lives, and the host never suspends.
2. `issue:d69b31c31068` (already fixed on `dev` by commit `dfba6fb73e`, "fix(sdd-supervision):
   TASK-6919 review fixes"). `transcript_mtime(worktree, *, since, env)` now ignores a Claude
   transcript older than the tmux session, and `test_stale_transcript_is_ignored`
   (`test_supervision.py:146`) covers the end-to-end case. **Do not change that code.** This task
   only adds one direct boundary test, so the issue can be closed with evidence.

---

## Scope

**Ladder**: R3 · reuses `Path.read_text(encoding="utf-8", errors="replace")` · est. 2 LOC

- Decode both stat reads with `encoding="utf-8", errors="replace"`.
- Add `test_tree_cpu_ticks_tolerates_non_utf8_process_name`.
- Add `test_transcript_since_boundary`.

**NOT in scope**:
- `transcript_mtime`, `sample_workers`, `observe` — no code change (the transcript fix is merged).
- `_parse_stat` — it already splits after the last `)`.
- `_watcher_running` (reads `cmdline` as bytes, not affected).
- Any other function of `supervision.py`.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` | MODIFY | Two `read_text` calls get `encoding="utf-8", errors="replace"` |
| `packages/ai-parrot/tests/sdd/test_supervision.py` | MODIFY | Two new tests |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `24c1eed180`.

### Verified Imports
```python
from parrot.sdd.scripts import supervision, worktree_status  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:10
from pathlib import Path  # verified: packages/ai-parrot/tests/sdd/test_supervision.py:5
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/supervision.py
def _parse_stat(text: str) -> _Proc:  # line 147 — close = text.rfind(")"); fields after it are numeric
def _start_ticks(proc_root: Path, pid: int) -> int:  # line 166; line 168:
    #     return _parse_stat((proc_root / str(pid) / "stat").read_text()).start
def _scan(proc_root: Path) -> dict[int, _Proc]:  # line 171; line 179:
    #             text = (entry / "stat").read_text()
def tree_cpu_ticks(pid: int, *, proc_root: Path = Path("/proc")) -> int:  # line 228
def transcript_mtime(worktree: Path, *, since: int, env: Mapping[str, str] | None = None) -> int | None:  # line 286
    # slug = re.sub(r"[^A-Za-z0-9]", "-", str(worktree.resolve())); reads $HOME/.claude/projects/<slug>/**/*.jsonl
    # a file counts only when st_mtime_ns >= since * 1_000_000_000

# packages/ai-parrot/tests/sdd/test_supervision.py
def write_proc(root: Path, pid: int, *, ppid: int = 1, start: int = 1000, utime: int = 0, stime: int = 0,
               cutime: int = 0, cstime: int = 0, comm: str = "bash") -> None:  # line 102
    # writes f"{pid} ({comm}) " + fields to root/<pid>/stat as text
def test_stale_transcript_is_ignored(fake_run: FakeRun, tmp_path: Path) -> None:  # line 146 — keep unchanged
def test_sample_workers_keeps_only_worker_sessions(fake_run: FakeRun, tmp_path: Path) -> None:  # line 173 (no decorator)
def test_tree_cpu_ticks_rejects_missing_root(tmp_path: Path) -> None:  # line 353 (no decorator)
```
`supervision.os` is the `os` module (the tests already call `supervision.os.utime`).

### Does NOT Exist
- ~~`supervision._read_stat`~~ — there is no shared reader; both call sites read the file themselves
- ~~`write_proc(..., raw=...)` / a bytes parameter~~ — write the text record first, then rewrite the file with `write_bytes`
- ~~`transcript_mtime(worktree, env)` without `since`~~ — `since` is a required keyword argument
- ~~`errors="surrogateescape"` as the chosen handler~~ — the spec fixes `errors="replace"`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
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
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_start_ticks",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#_scan",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/supervision.py#transcript_mtime"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Only the two `read_text` argument lists change. Keep the `except (FileNotFoundError, ProcessLookupError)` of `_scan`.
- `test_tree_cpu_ticks_skips_a_process_exiting_mid_read` patches `Path.read_text` with a
  `(path, *args, **kwargs)` wrapper, so keyword arguments pass through it unchanged.

### References in Codebase
- `packages/ai-parrot/tests/sdd/test_supervision.py:328` — `test_tree_cpu_ticks_sums_descendants`, the shape of a proc-tree test
- `packages/ai-parrot/tests/sdd/test_supervision.py:146` — `test_stale_transcript_is_ignored`, how a transcript is placed and dated

---

## Implementation Blueprint

### Steps (in order)
1. Change the two `read_text` calls — *why*: this is the fix for `issue:c12173930dcc`.
2. Add the non-UTF-8 test — *why*: it fails with `UnicodeDecodeError` before step 1.
3. Add the transcript boundary test — *why*: regression evidence for `issue:d69b31c31068`; it passes without any code change.
4. Run the Validation Command and `ruff check` on both files.

### `packages/ai-parrot/src/parrot/sdd/scripts/supervision.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '    return _parse_stat((proc_root / str(pid) / "stat").read_text()).start' <file>)
# REPLACE line 168 with:
    return _parse_stat((proc_root / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")).start

# occurrences: 1 (verified: grep -c '            text = (entry / "stat").read_text()' <file>)
# REPLACE line 179 with:
            text = (entry / "stat").read_text(encoding="utf-8", errors="replace")
```
Also replace the docstring of `_scan` with:
```python
    """Read every process once. A process that exits during the scan is skipped; the caller's
    fingerprint comparison decides whether that exit changed the tree. A command name that is not
    valid UTF-8 is decoded with replacement: only the fields after it are used."""
```
**Why**: the command name is the only free-form part of the record and `_parse_stat` ignores it.

### `packages/ai-parrot/tests/sdd/test_supervision.py` (MODIFY)
```python
# INSERT directly above `def test_tree_cpu_ticks_rejects_missing_root(tmp_path: Path) -> None:` (line 353, no decorator)
def test_tree_cpu_ticks_tolerates_non_utf8_process_name(tmp_path: Path) -> None:
    """A command name that is not valid UTF-8 never fails the scan (issue:c12173930dcc)."""
    write_proc(tmp_path, 100, start=1000, utime=10)
    write_proc(tmp_path, 900, ppid=1, start=1050, utime=500)  # unrelated
    for pid in (100, 900):
        record = tmp_path / str(pid) / "stat"
        record.write_bytes(record.read_bytes().replace(b"(bash)", b"(\xff\xfe) x)"))

    assert supervision.tree_cpu_ticks(100, proc_root=tmp_path) == 10
    assert supervision._start_ticks(tmp_path, 100) == 1000


# INSERT directly above `def test_sample_workers_keeps_only_worker_sessions(` (line 173, no decorator)
def test_transcript_since_boundary(tmp_path: Path) -> None:
    """Only a transcript modified at or after the session's creation second counts (issue:d69b31c31068)."""
    env = {"HOME": str(tmp_path / "worker-home")}
    transcript = Path(env["HOME"]) / ".claude" / "projects" / "-repo-a" / "main.jsonl"
    transcript.parent.mkdir(parents=True)
    transcript.touch()

    supervision.os.utime(transcript, ns=(1_999_999_999, 1_999_999_999))
    assert supervision.transcript_mtime(Path("/repo/a"), since=2, env=env) is None

    supervision.os.utime(transcript, ns=(2_000_000_000, 2_000_000_000))
    assert supervision.transcript_mtime(Path("/repo/a"), since=2, env=env) == 2_000_000_000
```
Keep two blank lines between top-level functions.

---

## Acceptance Criteria

Covers: AC1, AC2

- [ ] Both stat reads use `encoding="utf-8", errors="replace"`
- [ ] `test_tree_cpu_ticks_tolerates_non_utf8_process_name` passes and fails on the old code
- [ ] `test_transcript_since_boundary` and the unchanged `test_stale_transcript_is_ignored` pass
- [ ] `transcript_mtime`, `sample_workers` and `observe` are byte-for-byte unchanged
- [ ] `ruff check` is clean on both files

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_supervision.py -q`

---

## Test Specification

The two blueprint tests above, plus the whole existing file, which must stay green. In the
Completion Note, record that `issue:d69b31c31068` was fixed by `dfba6fb73e` and is proven by
`test_stale_transcript_is_ignored` and `test_transcript_since_boundary`.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug scripts-supervision-fixes --feature-id FEAT-1108`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — none
4. **Verify the Codebase Contract** — confirm every import, signature and anchor line above before
   writing; earlier tasks of this feature shift line numbers, so locate each edit by its anchor text.
   If anything has changed, update the contract FIRST, then implement
5. **Update status** in `sdd/tasks/index/scripts-supervision-fixes.json` → `"in-progress"`
   (set `started_at`) and commit only that index file
6. **Implement** — apply the Implementation Blueprint blocks; never change a signature, name or path the blueprint fixes
7. **Verify** all acceptance criteria are met — run the Validation Commands
8. **Commit** — stage only the files this task lists (never `git add .` / `-A`)
9. **Close the task** with `parrot sdd task close TASK-6995 scripts-supervision-fixes verified`
10. **Fill in the Completion Note** below, then commit the staged SDD state

---

## Completion Note

- Task: TASK-6995
- Feature: scripts-supervision-fixes
- Implementation SHA: b75ec01efb55aafb9cf02c1c1917a6742916232e
- Closed at (UTC): 2027-01-01T02:22:53+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 1 · Duration: 56s · Tokens: 92407 |
