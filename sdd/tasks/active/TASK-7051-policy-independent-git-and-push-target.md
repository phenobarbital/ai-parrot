# TASK-7051: Make ledger delivery independent of the event loop policy and push to the configured branch

**Feature**: FEAT-1113 — Ledger Integration Fixes
**Spec**: `sdd/specs/ledger-integration-fixes.spec.md`
**Status**: pending
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned
**Discovered-from**: `issue:3ff87b1ddb07`
**Discovered-from**: `issue:93d49469d5a3`

---

## Context

Implements spec §3 Modules 1 and 2, both in `integration.py`.

- `issue:3ff87b1ddb07`: after a push, `_dispatch_published` loads the Jira toolkit, which calls `uvloop.install()` while
  the standard loop runs. On Python 3.12 the next `asyncio.create_subprocess_exec` asks uvloop's policy for a child
  watcher, and it has none: `_git` raises a bare `NotImplementedError`.
- `issue:93d49469d5a3`: `_attempt` pushes to a literal `refs/heads/dev` and verifies `self.branch`.

---

## Scope

**Ladder**: R6 · reuses `_git` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:241`) and `self.branch` (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:338`) · est. 11 LOC

- Run Git in `_git` with `asyncio.to_thread(subprocess.run, ...)`; same signature, environment, decoding and timeout result.
- Push to `self.branch`.
- Add the three tests below.

**NOT in scope**: `issue_closure.py` (FEAT-1109 edits it); `jira_auto.py`; `issue:29fe77f92bdf`; other
`create_subprocess_exec` callers; any wiki page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | `import subprocess`, body of `_git`, push refspec |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py` | MODIFY | Two imports, a `branch` argument for `_batch_for`, three tests |

---

## Codebase Contract (Anti-Hallucination)

Line numbers are those of `origin/dev` at `f6051579ab`.

### Verified Imports
```python
import subprocess  # new in integration.py (standard library); already at test_ledger_outbox_integration.py:6
import asyncio  # new in the test file (standard library)
from parrot.knowledge.wiki.ledger.integration import LedgerIntegrator, _git  # add _git to the block at test_ledger_outbox_integration.py:12
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py
class GitResult(BaseModel):  # returncode: int, stdout: str, stderr: str
async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:  # line 241
class LedgerIntegrator:  # self.branch = outbox.branch (line 338)
    async def remote_event_ids(self) -> set[str]:  # line 349
    async def integrate(self, batch: LedgerBatch, *, max_attempts: int = 3) -> LedgerDeliveryReport:  # line 380
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py
class LedgerOutbox:
    def __init__(self, ledger_dir: Path, *, branch: str = "dev") -> None:  # line 213
# packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py
def _run_git(cwd: Path, *args: str) -> str:  # line 159
async def _batch_for(repo: Path, event: LedgerEvent):  # line 189
def _remote_dev(origin: Path) -> str:  # line 552
```

### Does NOT Exist
- ~~`LedgerIntegrator.ledger_branch`~~ — the attribute is `self.branch`
- ~~`GitResult.ok`~~ — compare `returncode`
- ~~`mocker`~~ fixture — use `monkeypatch`

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#_git",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator._attempt",
    "sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py#LedgerIntegrator.remote_event_ids"
  ]
}
```

---

## Implementation Notes

### Key Constraints
- The policy test is a plain `def` that starts its own `asyncio.SelectorEventLoop`. Do not turn it into an
  `async def` test: pytest may already run a uvloop loop, which hides the defect, and the test then passes on the
  unfixed code.
- The stand-in policy avoids a uvloop import, which is not installed on every platform.

---

## Implementation Blueprint

### Steps (in order)
1. Edit the tests first and run them: the policy test and the branch test must fail — *why*: it proves they detect the defects.
2. Add the import and replace the body of `_git` — *why*: a worker thread needs no child watcher.
3. Change the push refspec — *why*: fetch, base and verification already use `self.branch`.
4. Run the Validation Commands.

### `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -c '^import shutil$' integration.py)
# AFTER — insert below `import shutil` (verified: integration.py:12)
import subprocess
```
```python
# occurrences: 1 (verified: grep -cF 'async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:' integration.py)
# REPLACE the whole function (verified: integration.py:241-259) with
async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:
    """Run one git command in a worker thread; a timeout yields returncode -1.

    Not ``asyncio.create_subprocess_exec``: on Python 3.12 that asks the global event loop policy for a child
    watcher, and a Jira dispatch in this process can replace the policy with uvloop's, which has none.
    """
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    command = ["git", "-C", str(cwd), *args]
    try:
        done = await asyncio.to_thread(subprocess.run, command, capture_output=True, env=env, timeout=timeout)
    except subprocess.TimeoutExpired:
        return GitResult(returncode=-1, stdout="", stderr=f"git {' '.join(args)} timed out")
    return GitResult(returncode=done.returncode, stdout=done.stdout.decode(), stderr=done.stderr.decode())
```
```python
# occurrences: 1 (verified: grep -cF '"HEAD:refs/heads/dev"' integration.py)
# REPLACE the line `                pushed = await _git("push", self.remote, "HEAD:refs/heads/dev", cwd=tmp)` (verified: integration.py:808) with
                pushed = await _git("push", self.remote, f"HEAD:refs/heads/{self.branch}", cwd=tmp)
```
**Why**: Callers only see `GitResult`, so nothing else changes. `subprocess.run` kills Git when its timeout expires.

### `packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py` (MODIFY)
```python
# occurrences: 1 each (verified: grep -c '^import json$' / '^    LedgerIntegrator,$')
# BEFORE — insert above `import json` (verified: test_ledger_outbox_integration.py:5)
import asyncio
# AFTER — insert below `    LedgerIntegrator,` in the integration import (verified: test_ledger_outbox_integration.py:14)
    _git,
```
```python
# occurrences: 1 (verified: grep -cF 'async def _batch_for(repo: Path, event: LedgerEvent):' test file)
# REPLACE that line (verified: test_ledger_outbox_integration.py:189) with
async def _batch_for(repo: Path, event: LedgerEvent, branch: str = "dev"):
# occurrences: 2 of `    outbox = LedgerOutbox(ledger_dir)`: change ONLY the one inside `_batch_for` (line 194), to
    outbox = LedgerOutbox(ledger_dir, branch=branch)
```
```python
# append at the end of the file, after two blank lines
# issue:3ff87b1ddb07 — a Jira dispatch may replace the asyncio policy (uvloop.install()) while the loop is running.


class _PolicyWithoutChildWatcher(asyncio.DefaultEventLoopPolicy):
    """Stand-in for uvloop's policy, which has no child watcher on Python 3.12."""

    def get_child_watcher(self) -> asyncio.AbstractChildWatcher:
        """Fail as asyncio's abstract policy does."""
        raise NotImplementedError


def test_delivery_survives_a_policy_change_made_by_the_jira_dispatch(
    two_clones: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Git calls after the dispatch still work, so a closure can verify what it has just delivered."""
    _, first, _ = two_clones
    event = _ev("insight.recorded", "spec:policy", {"fact": "p", "title": "p", "derived_from": "spec:FEAT-1031"}, 34)

    async def _dispatch(_root: Path, _branch: str) -> int:
        asyncio.set_event_loop_policy(_PolicyWithoutChildWatcher())
        return 0

    async def _deliver() -> tuple[str, set[str]]:
        outbox, batch = await _batch_for(first, event)
        integrator = LedgerIntegrator(first, outbox)
        report = await integrator.integrate(batch)
        assert isinstance(asyncio.get_event_loop_policy(), _PolicyWithoutChildWatcher)
        return report.status, await integrator.remote_event_ids()

    monkeypatch.setattr("parrot.knowledge.wiki.ledger.integration.dispatch", _dispatch)
    previous = asyncio.get_event_loop_policy()
    # The closeout CLI starts on the standard loop; pytest may already run uvloop's, which needs no child watcher.
    asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    try:
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            status, known = runner.run(_deliver())
    finally:
        asyncio.set_event_loop_policy(previous)

    assert status == "delivered"
    assert event.event_id in known


async def test_git_timeout_is_reported_as_minus_one(tmp_path: Path) -> None:
    """A git command that exceeds its timeout is killed and reported, never raised."""
    _run_git(tmp_path, "init", "--quiet")
    _run_git(tmp_path, "config", "alias.wait", "!sleep 5")

    result = await _git("wait", cwd=tmp_path, timeout=0.2)

    assert result.returncode == -1
    assert result.stderr == "git wait timed out"


# issue:93d49469d5a3 — the push goes to the configured ledger branch.


async def test_delivery_pushes_to_the_configured_ledger_branch(two_clones: tuple[Path, Path, Path]) -> None:
    """With a ledger branch other than dev the batch lands there, is verified there, and dev does not move."""
    origin, first, _ = two_clones
    _run_git(first, "push", "origin", "HEAD:refs/heads/ledger-data")
    event = _ev("insight.recorded", "spec:branch", {"fact": "b", "title": "b", "derived_from": "spec:FEAT-633"}, 35)
    outbox, batch = await _batch_for(first, event, branch="ledger-data")
    before = _remote_dev(origin)

    report = await LedgerIntegrator(first, outbox).integrate(batch)

    assert report.status == "delivered", report.error_code
    assert event.event_id in _run_git(origin, "show", "refs/heads/ledger-data:sdd/ledger/events.jsonl")
    assert _remote_dev(origin) == before
```

### FILL IN checklist
- [ ] None. Every block was run as written against `b21269d991`: two of the three tests fail before the fix, and all 35 tests of the file pass after it.

---

## Acceptance Criteria

Covers: AC1, AC2, AC3, AC4

- [ ] The policy test fails with `NotImplementedError` on the unfixed `_git` and passes after the change
- [ ] A timed out command returns `returncode` -1 and `git <args> timed out`
- [ ] A batch for `ledger-data` is delivered there and `dev` does not move
- [ ] `ruff check` passes on both files and no other file outside `sdd/` changes

---

## Validation Commands

- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_outbox.py -q`
- `pytest packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_acceptance.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_issue_closure.py -q`

---

## Test Specification

The three tests in the blueprint are the complete test set. Existing tests in the file must keep passing unchanged.

---

## Agent Instructions

1. Work in the feature worktree (`parrot sdd worktree ensure --slug ledger-integration-fixes --feature-id FEAT-1113`), never on `dev`.
2. Read the spec and confirm each anchor with `grep -nF`; if a count differs, stop and report the drift.
3. Apply the blueprint blocks as written, then run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the two listed files, close the task with `parrot sdd task close TASK-7051 ledger-integration-fixes verified`, and fill in
   the Completion Note.

---

## Completion Note

*(Agent fills this in when done)*

**Completed by**: <session or agent ID>
**Date**: YYYY-MM-DD
**Notes**: What was implemented, any deviations from scope, issues encountered.

**Deviations from spec**: none | describe if any
