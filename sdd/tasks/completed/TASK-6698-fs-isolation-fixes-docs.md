# TASK-6698: Documentation — wiki/tools/repl-worker-sandbox.md

**Feature**: FEAT-1065 — REPL worker filesystem isolation fixes (app root grants, unconfined native threads)
**Spec**: `sdd/specs/repl-worker-fs-isolation-fixes.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6696, TASK-6697
**Assigned-to**: unassigned
**Discovered-from**: `issue:c21bdf08449d`
**Discovered-from**: `issue:4ac999aa6abd`

---

## Context

The spec's `docs.policy` is `required` with `wiki/tools/repl-worker-sandbox.md`. FEAT-1060 left two "Known limit"
bullets in §7.10 of that page: the `sys.path` grant exposes the application root when `STATIC_DIR` is outside it
(issue:c21bdf08449d), and pre-existing native threads stay unconfined (issue:4ac999aa6abd). TASK-6696 and TASK-6697 fix
both. This task rewrites §7.10 to describe the shipped behaviour (spec §3 M1 and M2, wiki bullets) and adds a content
check to `test_sandbox_docs.py`.

---

## Scope

- Rewrite four §7.10 bullets and replace the two "Known limit" bullets as the blueprint says.
- Add `test_section_7_10_states_the_feat_1065_rules` to `test_sandbox_docs.py`.
- Keep every phrase the existing tests need in §7.10: `Landlock`, `issue:ebb0fe50bccb`, `/dev/shm`, `96 random bits`;
  never write `not enforced by the operating system` or `warm reuse` in §7.10.

**NOT in scope**: code changes; other sections of the page; the FEAT-1060 spec; the page frontmatter (keep `title:`,
`parrot sdd techwiki check` needs it).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/tools/repl-worker-sandbox.md` | MODIFY | §7.10: grants, app-root refusal, thread rules; drop both "Known limit" bullets |
| `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py` | MODIFY | content check for the new §7.10 rules |

---

## Codebase Contract (Anti-Hallucination)

Verified on origin/dev `b43a52e127`.

### Verified Imports
```python
# test_sandbox_docs.py imports no parrot code (module docstring); it already has:
from pathlib import Path
import pytest
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py
WIKI_PAGE = Path("wiki") / "tools" / "repl-worker-sandbox.md"
SECTION_7_10 = "### 7.10 Before enabling stage B"
def _section(text: str, heading: str) -> str  # body up to the next level 1-3 heading
@pytest.fixture(scope="module")
def wiki_text() -> str
def test_section_7_10_names_landlock(wiki_text)       # needs "Landlock", "issue:ebb0fe50bccb", "/dev/shm", "96 random bits"
def test_section_7_10_drops_the_old_bullets(wiki_text) # forbids "not enforced by the operating system", "warm reuse"
def test_ac4_retires_a_worker_that_ran_code(ac4_line: str) -> None  # line 117, last test (file ends at 128)

# wiki/tools/repl-worker-sandbox.md — frontmatter "title:" (lines 1-3); "### 7.10 Before enabling stage B" (870),
# "### 7.11 Staging procedure and rollback" (904). §7.10 bullets start at:
#   872 "- Separation between agent-scope sessions is enforced by Linux Landlock. A"
#   883 "- Agent scope needs Landlock. Where it is unavailable (not Linux on x86_64 or"
#   887 "- A Landlock failure inside a worker, or a Python thread other than the main"
#   889 "- The code gate still lets some file calls through ..." (keep unchanged)
#   893 "- Known limit: the `sys.path` directories normally include the application root."
#   898 "- Known limit: the restriction covers the main thread and what it starts later."

# Shipped names this page documents (created by TASK-6696 / TASK-6697):
# fs_isolation.worker_read_paths(own_dir, *, app_root=None), fs_isolation.exposing_root(app_root, roots),
# ReplPoolRegistry.register() refusal (RuntimeError -> BotManager keeps turn scope),
# fs_isolation.NATIVE_THREAD_CAPS, fs_isolation.native_thread_caps(abi), LANDLOCK_RESTRICT_SELF_TSYNC on ABI 8+.
```

### Does NOT Exist
- ~~`parrot sdd techwiki check --page`~~ — the command takes `--spec`, `--root`, `--json` only
- ~~a configuration switch that turns TSYNC off~~ — do not document one
- ~~a `STATIC_DIR` requirement~~ — after FEAT-1065 the operator no longer has to keep `STATIC_DIR` inside the app root

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/tools/repl-worker-sandbox.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Plain short sentences, inline code in backticks, wrapped near 80 columns like the rest of §7.10.
- Before writing, read the merged code of TASK-6696 and TASK-6697 and describe what it does. If it differs from the
  text below, the code wins: adjust the text and record the difference in the Completion Note.

### References in Codebase
- `packages/ai-parrot/src/parrot/tools/repl_worker/fs_isolation.py` — `worker_read_paths`, `restrict_filesystem`, `NATIVE_THREAD_CAPS`
- `packages/ai-parrot/src/parrot/tools/repl_worker/registry.py` — `register` preflight
- `packages/ai-parrot/src/parrot/tools/repl_worker/handle.py` — `_spawn_env`
- `packages/ai-parrot-server/src/parrot/manager/manager.py:1628-1629` — refusal keeps turn scope

---

## Implementation Blueprint

### Steps (in order)
1. Rewrite bullet 872 (grants) — *why*: it still lists "the `sys.path` directories" (AC-1).
2. Extend bullet 883 (agent scope needs Landlock) with the app-root refusal — *why*: AC-2.
3. Rewrite bullet 887 (bootstrap failures) with the below-ABI-8 thread rule — *why*: AC-3.
4. Replace bullets 893 and 898 with one "Threads" bullet — *why*: both limits are fixed (AC-4).
5. Add the docs test, run the Validation Command and `parrot sdd techwiki check` — *why*: AC-5, AC-6.

### `wiki/tools/repl-worker-sandbox.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c -x '- Separation between agent-scope sessions is enforced by Linux Landlock. A' wiki/tools/repl-worker-sandbox.md) -->
<!-- REPLACE the bullet starting at line 872 (through "Turn-scope (A) workers are not restricted.") with: -->
- Separation between agent-scope sessions is enforced by Linux Landlock. A
  shared worker can read and write its own output directory. It can also read
  the Python install (`sys.prefix`, `sys.base_prefix`, `sys.exec_prefix` and the
  `sys.path` directories beneath them), the source directories that `.pth`
  files or `PYTHONPATH` put on `sys.path` (editable installs), `/usr`, `/lib`,
  `/lib64`, `/etc`, `/dev/null` (also writable) and `/dev/urandom`. The
  application root (`BASE_DIR`), its `settings/`, `agents/`, `plugins/` and
  `env/` directories and the working directory are never granted, wherever
  `STATIC_DIR` points. For Arrow DataFrame injection it can open files beneath
  `/dev/shm` for reading and writing but cannot list that directory, and the
  host names each block with 96 random bits. Nothing else can be opened.
  `TMPDIR` and `MPLCONFIGDIR` point at its own directory. A path that contains a
  worker's directory is never readable, so a lazy import from such a path fails
  after the restriction; that is fail-closed by design. Turn-scope (A) workers
  are not restricted.

<!-- occurrences: 1 (verified: grep -c -x '- Agent scope needs Landlock. Where it is unavailable (not Linux on x86_64 or' ...) -->
<!-- AFTER the end of that bullet ("keeps it on turn scope (A).", line 886) append to the same bullet: -->
  It also refuses the agent when the application root lies beneath a readable
  root, for example an app in `/usr/src/app` or inside an interpreter prefix:
  Landlock cannot deny a path beneath a granted one.

<!-- occurrences: 1 (verified: grep -c -x '- A Landlock failure inside a worker, or a Python thread other than the main' ...) -->
<!-- REPLACE that bullet (lines 887-888) with: -->
- A Landlock failure inside a worker, a Python thread other than the main
  thread when the restriction is applied, or, below Landlock ABI 8, any other
  thread at all fails its bootstrap with `WorkerBootstrapError`; the worker
  never serves without the restriction.

<!-- occurrences: 1 each (verified: grep -c -x on the two "- Known limit:" bullet first lines, 893 and 898) -->
<!-- REPLACE both "Known limit" bullets (lines 893-902) with: -->
- Threads: on Landlock ABI 8 or later (Linux 7.0+) the restriction is applied
  to every thread of the worker with `LANDLOCK_RESTRICT_SELF_TSYNC`, native
  thread pools included. Below ABI 8 an isolated worker is started with
  `NATIVE_THREAD_CAPS` (`OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`,
  `MKL_NUM_THREADS=1`, `NUMEXPR_MAX_THREADS=1`, `POLARS_MAX_THREADS=1`,
  `RAYON_NUM_THREADS=1`, `JE_ARROW_MALLOC_CONF=background_thread:false`), so its
  bootstrap starts no native pool, and it refuses to serve while any other
  thread exists. A `setup_code` that starts a native pool (polars, for example)
  therefore makes such a worker fail closed; on ABI 8+ the pool is confined.
```
**Why**: the text follows spec §3 M1/M2 wiki bullets; `/dev/shm`, `96 random bits`, `Landlock` and the
`issue:ebb0fe50bccb` bullet stay, so the FEAT-1060 checks keep passing.

### `packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c -x 'def test_ac4_retires_a_worker_that_ran_code(ac4_line: str) -> None:' test_sandbox_docs.py)
# APPEND at the end of the file (after that test, which ends at line 128), with two blank lines before it


def test_section_7_10_states_the_feat_1065_rules(wiki_text: str) -> None:
    """§7.10 states the FEAT-1065 grants, the app-root refusal and the thread rules, and has no "Known limit" left."""
    body = " ".join(_section(wiki_text, SECTION_7_10).split())
    for phrase in (".pth", "PYTHONPATH", "BASE_DIR", "/usr/src/app", "LANDLOCK_RESTRICT_SELF_TSYNC", "ABI 8",
                   "NATIVE_THREAD_CAPS", "turn scope"):
        assert phrase in body
    assert "Known limit" not in body
```
**Why**: pins the new rules the way the FEAT-1060 checks pin theirs; extend the module docstring's first line to name
FEAT-1065 as well.

### FILL IN checklist
- [ ] Adjust any sentence the merged code contradicts; record it in the Completion Note
- [ ] Extend the module docstring of `test_sandbox_docs.py` to mention FEAT-1065

---

## Acceptance Criteria

- [ ] AC-1. §7.10 lists the read grants by provenance and says the app root, `settings/`, `agents/`, `plugins/`,
  `env/` and the working directory are never granted.
- [ ] AC-2. §7.10 says agent scope is refused (turn scope kept) when the app root lies beneath a readable root.
- [ ] AC-3. §7.10 states TSYNC on ABI 8+, and the caps plus the refusal below ABI 8.
- [ ] AC-4. No "Known limit" bullet is left in §7.10; the FEAT-1060 checks still pass.
- [ ] AC-5. `pytest packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py -q` passes.
- [ ] AC-6. `parrot sdd techwiki check --spec sdd/specs/repl-worker-fs-isolation-fixes.spec.md --root .` passes.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/repl_worker/test_sandbox_docs.py -q`

---

## Test Specification

See the test block in the Implementation Blueprint.

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug repl-worker-fs-isolation-fixes --feature-id FEAT-1065`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6696 and TASK-6697 must be `"done"` in the per-spec index
4. **Verify the Codebase Contract** (line numbers, the merged code) before editing
5. **Update status** → `"in-progress"` and commit only the index file
6. **Implement** from the blueprint
7. **Verify** with the Validation Command and the techwiki check
8. **Commit** only the two files above
9. **Close the task** with `parrot sdd task close TASK-6698 repl-worker-fs-isolation-fixes verified`
10. **Fill in the Completion Note**, then commit the staged SDD state

---

## Completion Note


- Task: TASK-6698
- Feature: repl-worker-fs-isolation-fixes
- Implementation SHA: 269f57f0622d3c873f84c0903dbdcadaf088c7ac
- Closed at (UTC): 2026-12-20T11:56:14+00:00
- Fix commits: 269f57f0622d3c873f84c0903dbdcadaf088c7ac

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| feedback | coder-feedback:37f52a757f56d701ee73b5d6: corrected an overstated grant claim in §7.10 |
| seat_summary | Seat: gpt-5.6-terra · Backend: codex · Model: gpt-5.6-terra · Attempts: 1 · Duration: 247s · Tokens: n/a |
| validation | Engine run (before the review fix): 6 passed. After the fix the engine run skipped everything as cached, so test_sandbox_docs.py was run directly at this SHA: 6 passed (issue:664d284ee42e). |
