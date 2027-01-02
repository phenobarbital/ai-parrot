---
jira: NAV-11124
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling]
tags: [ledger, closeout, git]
docs:
  policy: none
---

# Feature Specification: Ledger Integration Fixes

**Feature ID**: FEAT-1113
**Date**: 2027-01-02
**Author**: Jesus Lara (with Claude)
**Status**: approved
**Target version**: Next release; version unassigned

---

## 1. Motivation & Business Requirements

### Problem Statement

`LedgerIntegrator` delivers ledger events to the shared branch. Two defects were verified on `origin/dev` at `f6051579ab`:

| Issue | Severity | State on `origin/dev` | Handling here |
|---|---|---|---|
| `issue:3ff87b1ddb07` | minor | Reproduced. After a delivery, `_dispatch_published` loads the Jira toolkit, which calls `uvloop.install()` while the standard loop runs. The next `_git` call fails with a bare `NotImplementedError`, and `closeout confirm` reports `invalid` after it has closed the issues | Fix (M1) |
| `issue:93d49469d5a3` | minor | Reproduced. `_attempt` pushes to a literal `refs/heads/dev` although it fetches, bases on and verifies `self.branch` | Fix (M2) |
| `issue:29fe77f92bdf` | minor | Same fix group, and it needs an owner decision | Not covered: see Non-Goals and §8 |

### Goals

- G1. A delivery, and the verification after it, work whatever event loop policy a Jira dispatch leaves behind.
- G2. A batch is pushed to the ledger branch it was sealed for.

### Non-Goals (explicitly out of scope)

- `issue:29fe77f92bdf`: an exit for an operation that stays `revision_unavailable` for good. Owner decision.
- Any edit to `packages/ai-parrot/src/parrot/sdd/scripts/issue_closure.py`: the live FEAT-1109 feature edits it, and
  both fixes belong in the integrator.
- Stopping `navconfig` from installing uvloop, or moving the Jira dispatch to another process.
- The other `asyncio.create_subprocess_exec` callers (`decisions/approvals.py`, `repo_build.py`,
  `coder_preflight.py`): none is known to run after a Jira dispatch.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:03ac13b8e3fc6c76daac1d29e8543881107e7f02dc0dea06024b437e2c1b9fec evaluation_digest=sha256:4e8c5c57bb5c70bccff2cd506f766626565e00e4fa96f7be2e8306302bb6fc30 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**Git calls (M1).** `integration._git` runs `subprocess.run` through `asyncio.to_thread` instead of
`asyncio.create_subprocess_exec`. On Python 3.12 the latter asks the global policy for a child watcher, and uvloop's
policy has none. A thread needs no child watcher, so the policy no longer matters. The signature, the environment, the
decoding and the timeout result (`returncode` -1, `git <args> timed out`) stay as they are.

**Push target (M2).** `LedgerIntegrator._attempt` pushes `HEAD:refs/heads/{self.branch}`.

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `issue_closure._delivery` | unchanged | Calls `integrate()` and then `remote_event_ids()`; the second call stops failing |
| `wikitoolkit ledger outbox integrate` | unchanged | Same integrator |

### New Public Interfaces

None.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Policy-independent Git calls | R6 | `_git` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:241` | G1, AC1, AC2 | 1 function body, 1 import | ~10 |
| M2: Configured push target | R6 | `self.branch` — verified: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py:338` | G2, AC3 | 1 argument | ~1 |

Totals: 2 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 0 · deferred 0 · est. new LOC 11

### Module 1: Policy-independent Git calls
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- **Responsibility**: Run Git without asyncio's child watcher.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies integration.py
  async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:  # verified: integration.py:241
      """Run one git command in a worker thread; a timeout yields returncode -1."""
  ```

### Module 2: Configured push target
- **Path**: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- **Responsibility**: Push to `self.branch`.
- **Depends on**: existing modules only
- **Interface Skeleton**:
  ```python
  # modifies integration.py — LedgerIntegrator._attempt  # verified: integration.py:808
  #   pushed = await _git("push", self.remote, f"HEAD:refs/heads/{self.branch}", cwd=tmp)
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_git_timeout_is_reported_as_minus_one` | M1 | The rewritten body keeps the timeout result |

### Integration Tests
| Test | Description |
|---|---|
| `test_delivery_survives_a_policy_change_made_by_the_jira_dispatch` | On the standard loop, the dispatch swaps the policy; delivery and the next read succeed |
| `test_delivery_pushes_to_the_configured_ledger_branch` | A batch for `ledger-data` lands there and `dev` does not move |

### Validation Contract

tests:
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py
- packages/ai-parrot/tests/knowledge/wiki/test_cli_ledger_outbox.py
- packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_acceptance.py
- packages/ai-parrot/tests/sdd/test_issue_closure.py
markers: none

## 5. Acceptance Criteria

- [ ] **AC1** When the Jira dispatch of a delivery replaces the asyncio policy with one that has no child watcher, `integrate()` returns `delivered` and a following `remote_event_ids()` returns the delivered events.
- [ ] **AC2** `integration._git` keeps its signature, and a command that exceeds its timeout returns `returncode` -1 with `git <args> timed out` instead of raising.
- [ ] **AC3** A batch sealed for a ledger branch other than `dev` is pushed to that branch and reported `delivered`, and `dev` does not move.
- [ ] **AC4** Only `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` and `packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py` change outside `sdd/`, and no public symbol or dependency is added.

---

## 6. Codebase Contract

### Verified Imports
```python
import subprocess  # standard library; not yet imported in integration.py
from parrot.knowledge.wiki.ledger.integration import LedgerIntegrator, _git  # LedgerIntegrator verified: test_ledger_outbox_integration.py:14
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py
class GitResult(BaseModel):  # returncode: int, stdout: str, stderr: str
async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:  # line 241
class LedgerIntegrator:
    def __init__(self, repo_root: Path, outbox: LedgerOutbox, *, remote: str = "origin") -> None:  # self.branch = outbox.branch, line 338
    async def remote_event_ids(self) -> set[str]:  # line 349
    async def integrate(self, batch: LedgerBatch, *, max_attempts: int = 3) -> LedgerDeliveryReport:  # line 380
    async def _dispatch_published(self) -> None:  # line 456
# packages/ai-parrot/src/parrot/knowledge/wiki/ledger/outbox.py
class LedgerOutbox:
    def __init__(self, ledger_dir: Path, *, branch: str = "dev") -> None:  # line 213
# packages/ai-parrot/src/parrot/sdd/jira_auto.py
async def dispatch(root: Path, ref: str, *, identity: str | None = None) -> int:  # line 676
```

### Does NOT Exist (Anti-Hallucination)
- ~~`LedgerIntegrator.ledger_branch`~~ — the attribute is `self.branch`
- ~~`GitResult.ok`~~ — compare `returncode`
- ~~a child watcher on uvloop's policy~~ — do not try to attach one

### Edit Sites (Blueprint Anchors)

Verified against: f6051579ab

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | `async def _git(*args: str, cwd: Path, timeout: float = 120.0) -> GitResult:` | `integration.py:241` | 1 |
| `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py` | MODIFY | `                pushed = await _git("push", self.remote, "HEAD:refs/heads/dev", cwd=tmp)` | `integration.py:808` | 1 |
| `packages/ai-parrot/tests/knowledge/wiki/test_ledger_outbox_integration.py` | MODIFY | `async def _batch_for(repo: Path, event: LedgerEvent):` | `test_ledger_outbox_integration.py:189` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Blocking work goes through `asyncio.to_thread`, as in the rest of the module; every Git call keeps its timeout.

### Known Risks / Gotchas
- Pytest may already run a uvloop loop, which needs no child watcher and hides the defect. The policy test must start
  its own `asyncio.SelectorEventLoop`; a plain `async def` test passes on the unfixed code.
- Cancelling the caller does not stop a Git command that already runs in the thread; its timeout still bounds it.

### External Dependencies

None.

---

## Decisions

```yaml
schema_version: 1
document_id: ledger-integration-fixes
entries: []
```

## Consequences

<!-- decision-audit: input_digest=sha256:03ac13b8e3fc6c76daac1d29e8543881107e7f02dc0dea06024b437e2c1b9fec evaluation_digest=sha256:4e8c5c57bb5c70bccff2cd506f766626565e00e4fa96f7be2e8306302bb6fc30 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- none

Coverage:
- Subsystems: bots, clients, config, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: closeout, git, ledger
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "outputs",
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "closeout",
      "git",
      "ledger"
    ]
  },
  "diagnostics": [],
  "evaluation_digest": "sha256:4e8c5c57bb5c70bccff2cd506f766626565e00e4fa96f7be2e8306302bb6fc30",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:03ac13b8e3fc6c76daac1d29e8543881107e7f02dc0dea06024b437e2c1b9fec",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "27e82ce95be2f39f18b60533117a3fe30f38b4a95c87fb24c1911ecf4d2e4bda"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [ ] Which explicit exit does a permanently `revision_unavailable` operation get (`issue:29fe77f92bdf`)? — Owner decision, not planned here.

---

## 9. Design Research Cross-Check

Status: skipped (no accepted exploration document; the design comes from reproduced ledger issues)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

---

## 10. Documentation

- **Policy**: `none` — `wiki/sdd-tooling/sdd/ledger-outbox.md` already says that the configured branch is the destination.

---

## Worktree Strategy

- **Isolation**: one feature worktree, one task (both edits are in the same file).
- **Cross-feature dependencies**: none. FEAT-1109 edits `issue_closure.py` and `closure_store.py`, not these files.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2027-01-02 | Jesus Lara (with Claude) | Initial draft from fixgroup:32d28bd45c80 |
