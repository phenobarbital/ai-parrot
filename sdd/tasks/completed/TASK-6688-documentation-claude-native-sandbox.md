# TASK-6688: Documentation — claude-native-sandbox.md (commit signing, desktop metadata, handoff, tmux minimum)

**Feature**: FEAT-1059 — dev-loop feature launcher fixes 2 (commit signing, worker-slot count, `--env` transport)
**Spec**: `sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-6684, TASK-6686, TASK-6687
**Assigned-to**: unassigned

---

## Context

Spec §10 (docs policy `required`), §3 Module 7, AC15. The page that documents worker launch and `--env`,
`wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`, must describe what FEAT-1059 changes for operators: commit-signing
deferral and re-sign (TASK-6684, TASK-6687), operator values in the desktop metadata, PATH/HOME session restore, the
handoff parent check and interrupt rule (TASK-6686), the tmux minimum, and the positional bare-argument message.

---

## Scope

**Ladder**: M7 R6 · reuses `### Worker environment variables (--env)` (`wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:136`) · est. 0 code LOC

Edit the page with exactly these five facts (spec §3 Module 7):
1. A new `### Commit signing in worker worktrees` section, placed directly above
   `### Worker environment variables (--env)` (:136). With `commit.gpgsign=true` the launcher defers signing in the
   worktree's `config.worktree` (only that worktree; the key and agent sockets never enter the sandbox) and prints a
   `launch-worker:` line; a deferral that fails stops the launch (exit 2). `parrot sdd worktree push-protection
   disable`, which `/sdd-done` runs before its push, re-signs the worker's unpushed commits (committer = you, author
   kept) and restores the configuration; if it cannot sign, it refuses and leaves the push guard in place, so nothing
   unsigned is pushed. Commits already on origin are never rewritten.
2. The notification paragraph at :69-71 ("The launch captures only PATH, HOME, DISPLAY, …"): the operator's values
   are captured even when the same name is forwarded with `--env`; forwarded values never are.
3. The transport paragraph at :168-182 ("#### Transport and reach"): forwarded PATH/HOME keep the operator's value in
   the session (later windows), other forwarded names are marked removed; the child also refuses a handoff whose
   parent directory is a symlink, foreign-owned, group/other-accessible or not a `parrot-sdd-env-` directory; a live
   child keeps its handoff when the launcher is interrupted after the session started. Also replace "and from the
   derived notification metadata" in that paragraph, which fact 2 contradicts.
4. The tmux minimum: `attach-session -E` needs tmux 2.1 or later (`switch-client -E` is verified on tmux 3.4).
5. In "#### Purpose and configuration" (:138-148): a bare `--env` argument that is not a valid name is reported by its
   position (`--env argument 2: invalid variable name (not shown; …)`), never by its text.

- Extend `test_worker_environment_techwiki` (`test_sdd_launch_env.py:593`) to check this spec too.

**NOT in scope**: code changes; `.claude/commands/sdd-done.md` or its twins (read-only to workers; spec §1 Deferred);
any other wiki page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | the five facts above |
| `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` | MODIFY | parametrize `test_worker_environment_techwiki` over both specs |

---

## Codebase Contract (Anti-Hallucination)

> Verified against `origin/dev` at `c353d2879a` (2026-12-20). TASK-6686 and TASK-6687 add tests to
> `test_sdd_launch_env.py` above line 593: re-locate the anchor by its text.

### Verified Imports
```python
# test_sdd_launch_env.py already imports json, subprocess, Path and pytest (lines 3-12); add nothing
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/sdd/test_sdd_launch_env.py
def test_worker_environment_techwiki() -> None:  # line 593 (occurrences: 1)
    # runs ["parrot", "sdd", "techwiki", "check", "--spec", "sdd/specs/env-vars-sdd-worker-launch.spec.md",
    #       "--root", ".", "--json"] with cwd = repo root (Path(__file__).resolve().parents[4]); asserts rc 0 and
    #       json "status" == "ok"

# wiki/sdd-tooling/dev_loop/claude-native-sandbox.md
#  :69   "The launch captures only PATH, HOME, DISPLAY, WAYLAND_DISPLAY,"            (occurrences: 1)
#  :136  "### Worker environment variables (`--env`)"                                 (occurrences: 1)
#  :138  "#### Purpose and configuration"
#  :168  "#### Transport and reach"
#  :175  "excluded from every tmux client the launcher creates (probes, polls, new-session,"   (occurrences: 1)
```
`parrot sdd techwiki check --spec sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md --root . --json` already returns
`{"status": "ok", "present": ["wiki/sdd-tooling/dev_loop/claude-native-sandbox.md"], ...}` on `c353d2879a`: the check
verifies that the declared page exists and is not empty, so passing it is necessary but not sufficient — the five
facts are the real acceptance.

### Does NOT Exist
- ~~a separate wiki page for commit signing~~ — the spec declares only this page.
- ~~`parrot sdd worktree signing`~~ — do not document a CLI verb; re-signing happens inside `push-protection disable`.
- ~~a `tmux -V` check in the launcher~~ — document the minimum only.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/dev_loop/claude-native-sandbox.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_sdd_launch_env.py", "action": "MODIFY"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_sdd_launch_env.py#test_worker_environment_techwiki"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- Describe behaviour as implemented: read `worktree_signing.py`, `worktree_push_protection.disable` and the
  `_launch` tmux path on the feature branch before writing, and quote the real `launch-worker:` line.
- Keep the page's existing style (short declarative sentences, no marketing); do not restructure other sections.
- Never put a real key path, token or secret in an example.

---

## Implementation Blueprint

### Steps (in order)
1. Read the merged implementation of TASK-6684, TASK-6686 and TASK-6687 — *why*: the page must match the code, not the spec.
2. Add the commit-signing section and edit the three paragraphs — *why*: the five facts of spec §3 Module 7.
3. Parametrize the techwiki test and run both validation commands.

### `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '### Worker environment variables (' claude-native-sandbox.md) — :136 -->
<!-- AFTER — insert directly ABOVE that heading: -->
### Commit signing in worker worktrees

<!-- FILL IN: fact 1, 4-7 sentences — bounded by AC15 and the implemented messages -->

<!-- :69-71 — REPLACE "any of them that was forwarded with --env is omitted from the captured values." with fact 2 -->
<!-- :168-182 — "#### Transport and reach": fact 3, and drop "and from the derived notification metadata" -->
<!-- fact 4 — one sentence at the end of "#### Transport and reach", next to "switch and attach" -->
<!-- :138-148 — "#### Purpose and configuration": fact 5 after "Invalid input exits 2 with a name-only diagnostic" -->
```
**Why**: these are the paragraphs that today state the old behaviour (forwarded names omitted from the metadata,
names removed in the session, no parent check); leaving them would contradict the new section.

### `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c 'def test_worker_environment_techwiki() -> None:' test_sdd_launch_env.py) — :593
# REPLACE the signature and the hard-coded spec path with a parametrization (body otherwise unchanged):
@pytest.mark.parametrize(
    "spec",
    ["sdd/specs/env-vars-sdd-worker-launch.spec.md", "sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md"],
)
def test_worker_environment_techwiki(spec: str) -> None:
    """Require the declared wiki page to pass the real documentation check for both launcher specs."""
    # ... "--spec", spec, ... (everything else as before)
```
**Why**: spec §4 extends this existing test rather than adding a new one.

### FILL IN checklist
- [ ] the commit-signing section text; bounded by AC15 fact 1
- [ ] paragraph edits for facts 2-5; bounded by AC15

---

## Acceptance Criteria

- [ ] AC15: the page documents the five facts of spec §3 Module 7, and `parrot sdd techwiki check --spec sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md --root .` passes.
- [ ] No sentence on the page still says forwarded names are omitted from the notification metadata.
- [ ] Both parametrized cases of `test_worker_environment_techwiki` pass.

---

## Validation Commands

> From the worktree, prefix with `PYTHONPATH=packages/ai-parrot/src`.

- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py::test_worker_environment_techwiki -q`
- `parrot sdd techwiki check --spec sdd/specs/dev-loop-feature-launcher-fixes-2.spec.md --root .`

---

## Test Specification

Documentation task; the only test change is the parametrization above (spec §4 row M7).

---

## Agent Instructions

When you pick up this task:

1. **Work in the feature worktree** — never on `base_branch`
   (`parrot sdd worktree ensure --slug dev-loop-feature-launcher-fixes-2 --feature-id FEAT-1059`)
2. **Read the spec** at the path listed above for full context
3. **Check dependencies** — TASK-6684, TASK-6686 and TASK-6687 must be `done` in `sdd/tasks/index/dev-loop-feature-launcher-fixes-2.json`
4. **Verify the Codebase Contract** before editing; re-locate the anchors by text
5. **Implement** exactly the files above; commit `docs(dev-loop-feature-launcher-fixes-2): TASK-6688 — <title>`
6. **Close** the task with the SDD close script and fill in the Completion Note

---

## Completion Note


- Task: TASK-6688
- Feature: dev-loop-feature-launcher-fixes-2
- Implementation SHA: ddec961ffd76ae9ce13d5165d5b9573b68789fe9
- Closed at (UTC): 2026-12-20T01:06:45+00:00
- Fix commits: 30fc0a39385e9a9e76819ac968e1500fd410a939

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 1 |
| seat_summary | Seat: qwen · Backend: nova · Model: qwen.qwen3-coder-next · Attempts: 2 (attempt 1 salvaged) · Duration: 484s · Tokens: 10922k/16k. Feedback: coder-feedback:8f224d0c8e24618bce878f19 |
