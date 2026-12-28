---
type: feature
base_branch: dev
projects: [ai-parrot, sdd-tooling, dev-loop]
tags: [sdd, dev-loop, finalize, fidelity, ruff, ledger-fix]
docs:
  policy: none
---

# Feature Specification: finalize_task fixes (review lineage, host-applied paths, ruff for the merge gate)

**Feature ID**: FEAT-1052
**Date**: 2026-12-19
**Author**: /sdd-fix (agent:sdd-fix:650a5e44), delegated authoring
**Status**: approved
**Target version**: next patch

**Discovered-from**: `issue:801b22685410` (primary), `issue:082ff53dccfa`, `issue:30d89e58b90c`, `issue:2dbafd651d08`, `issue:ff4409b74c35`, `issue:e6118efc7c50`

> Ledger-driven fix. Drains the `/sdd-fix` group `fixgroup:392cbbbcbe65` (lane `sdd`: `max_severity` is `major`;
> parents FEAT-1043, FEAT-1050, FEAT-909, FEAT-942, FEAT-966 and FEAT-974 are completed, so this is a new feature). The
> issue bodies are the requirement, checked against `origin/dev` @ `48993ee08f` (code identical to `548a164d2d`, the
> FEAT-1050 merge).
>
> **Already fixed, excluded:** the core defect four issues report (`_collect_changed_files` listing nothing for a merge
> commit) was fixed by `446e16489b` (FEAT-1050, PR #2433): it now runs
> `git show --format= --name-only --no-renames --diff-merges=first-parent <sha>` (`finalize_task.py:290-302`), and
> `test_merge_commit_changed_files_use_first_parent` passes on dev. `issue:aaa3334b2118` reports only that defect and is
> excluded (close it on `446e16489b`). `issue:801b22685410`, `issue:082ff53dccfa` and `issue:30d89e58b90c` also report
> the review-lineage gap; only that remainder is in scope here (§1 A). FEAT-909 (PR #2432) changed neither
> `finalize_task.py` nor `fidelity.py`, and the finalize error message is unchanged since FEAT-1043.

---

## 1. Motivation & Business Requirements

### Problem Statement

**A. A task cannot name its own commit when its review was recorded later (`issue:801b22685410` major,
`issue:082ff53dccfa`, `issue:30d89e58b90c`; the remainder after `446e16489b`).**
`_verify_evidence_refs` (`packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:181`) requires the review's
`head_sha` to be an ancestor of (or equal to) `implementation_sha` (`:223-238`). Both review producers record `head_sha`
as the worktree HEAD at record time: `coder_record_review` (`engine.py:3186-3199`) and `review_checkpoint.py:129-142`.
When tasks A and B of one chunk both merge (merge commits mA, then mB) before their reviews are recorded, both reviews
carry `head_sha = mB`:
- finalizing A with `implementation_sha = mA` fails: mB is not an ancestor of mA;
- finalizing A with `implementation_sha = mB` (the "post-merge HEAD" the worker guidance prescribes) fails since
  `446e16489b`, because mB diffed against its first parent is B's files, all `unexpected` for A. Before `446e16489b`
  this form passed vacuously, which is how FEAT-942, FEAT-966, FEAT-974 and FEAT-1050 tasks were closed.

So after the first-parent fix, every earlier task of a multi-task chunk whose review is recorded after a later merge
cannot be finalized at all. This second gap is therefore in scope: it became a hard block the day the first one was
fixed.

**B. `host_protected` is hidden, and a task with host-applied text has no finalize path (`issue:ff4409b74c35`,
`issue:2dbafd651d08`).** `check_fidelity` (`fidelity.py:70-90`) fails when a changed path is host-applied agent
configuration (`is_protected_agent_config`, `protected_paths.py:22`), but the `InvalidEvidenceError` at
`finalize_task.py:627-632` prints only `unexpected` and `sdd_touched`, so the operator saw
`unexpected=[] sdd_touched=[]` (FEAT-1043 TASK-6565). Naming the host commit fails `host_protected`; naming the coder
commit fails the review rule of A (the review was recorded after the host commit). A task with no coder commit at all
(FEAT-909 TASK-6541) has no supported path but `parrot sdd task close <id> <slug> verified` plus a hand-written
Completion Note, and nothing warns at decomposition: `check_task_graph.py` never looks at host protection.

**C. The merge gate requires ruff that nothing installs (`issue:e6118efc7c50`, major).** `check_banned_imports`
(`fidelity.py:93-138`) spawns `ruff_bin="ruff"` by bare name at the merge boundary (`engine.py:3884`, `engine.py:5025`)
and fails closed with `ruff: <OSError text>` (`fidelity.py:123-124`). Three gaps:
1. The workspace root `[dependency-groups] dev` (`pyproject.toml:62-78`) has no ruff, so `uv sync` (exact by default)
   installs none and removes one installed by hand (the 2026-12-17 workaround `uv pip install "ruff>=0.4"`). Ruff is
   only in ai-parrot's `dev` extra (`packages/ai-parrot/pyproject.toml:903`) and is already locked (`uv.lock:14521`,
   ruff 0.17.4).
2. The bare name ignores the interpreter's bin directory, which `resolve_bin` (`lint.py:93-109`) already handles for the
   lint gate because "the MCP server is launched by absolute path (`.venv/bin/parrot`), so its `PATH` may not include
   the venv that ships ruff/black".
3. `parrot self doctor` (`_check_sdd`, `doctor.py:392-413`) has no ruff check.

### Goals
1. A task finalizes with its own commit or merge commit as `implementation_sha` when its review was recorded later on
   the same line of history (after another task's merge or a host commit); a review from unrelated history, or from a
   descendant that `expected_head` does not contain, is still refused.
2. The finalize fidelity error names `host_protected` paths and says how such a task is finalized.
3. `parrot sdd task graph` warns about a task that declares host-applied agent configuration.
4. The merge gate finds ruff where the lint gate finds it and reports a missing ruff with the install command.
5. `uv sync` in the workspace installs ruff, and `parrot self doctor` reports a missing ruff in an SDD repository.

### Non-Goals (explicitly out of scope)
- Binding the review to the attempt's merge commit inside the engine (the alternative `issue:082ff53dccfa` suggests):
  `coder_record_review` lives in `engine.py`, which FEAT-1047 is editing, and the finalize-side rule (Goal 1) makes it
  unnecessary.
- A new evidence field for host commits ("excluded refs", `issue:ff4409b74c35`): finalize already diffs only the commits
  the evidence names (`issue:ed7f13cf3767`), so a host commit is simply left out of the evidence.
- Changing `_collect_changed_files`: fixed by `446e16489b`; `issue:aaa3334b2118` is excluded.
- Deferred: a runtime extra that installs ruff for downstream repositories. No extra exclusively brings the sdd-coder
  engine (it is core `parrot.flows.dev_loop.sdd_coder`), and adding ruff to core dependencies or to an LLM-client extra
  such as `claude-agent` would ship a lint binary to every production install. Justified once a managed downstream
  install requests an SDD extra; until then the doctor check (M3) names the one-line install.
- Deferred: a ruff check in the launcher preflight (`coder_preflight.py`, an MCP handshake). The issue accepts "doctor or
  the launcher preflight", and doctor is where the other tool checks live.
- Deferred: worker guidance wording `implementation_sha=<post-merge HEAD>` (`.claude/agents/sdd-worker.md:488` and its
  three copies) → "this task's own merge commit". It is host-applied text (`.claude/agents/` is OS-denied to worker
  seats) that FEAT-1047 is editing right now; the finalize error message (M1) carries the same instruction. Worth a
  host follow-up once FEAT-1047 has merged.
- Naming the new graph warning in `.claude/commands/sdd-task.md` (host-applied); the graph report prints it.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:3076e73e5bd3e780400d1226ffba93129cabc511c9b9e747d68848c24328a650 evaluation_digest=sha256:a385245cddbbeec6bf2887fbd7f72775ecd781fa9aba0a534feb3e87114d0598 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

**M1 — Review lineage and the fidelity message (A, B), `finalize_task.py` only.**
- New private helper `_require_review_lineage(review_head, implementation_sha, expected_head, repo_root, ref_path)`
  replaces the inline check at `finalize_task.py:223-238`. Rules, in order, each with `git merge-base --is-ancestor`
  through `_run_git(..., check=False)`:
  1. `review_head` is an ancestor of (or equal to) `implementation_sha` → accepted (today's rule: a later lint commit
     moved HEAD past the review; `test_review_head_older_ancestor_is_accepted`).
  2. `implementation_sha` is an ancestor of `review_head` AND `review_head` is an ancestor of (or equal to)
     `expected_head` → accepted (the review was recorded after another task's merge or a host commit on the same
     branch). The review saw the implementation, so this binding is no weaker than rule 1.
  3. `implementation_sha` is an ancestor of `review_head` but `review_head` is not in `expected_head`'s history →
     `InvalidEvidenceError`: "review evidence head_sha <h> descends from implementation_sha <i> but is not an ancestor of
     expected_head <e>: <ref_path>".
  4. Neither direction → `InvalidEvidenceError`: "review evidence head_sha <h> is not an ancestor of implementation_sha
     <i> and does not descend from it: <ref_path>" (keeps the `head_sha.*not an ancestor.*review-side-branch` match of
     `test_review_head_must_be_ancestor_of_implementation`, which uses a parentless commit).
  5. Any git exit other than 0 or 1 (unknown sha) → `InvalidEvidenceError` "... could not be checked ..." as today
     (keeps `test_review_head_unknown_to_repo_is_refused`).
- `_verify_evidence_refs` gains a 4th parameter `expected_head: str` (its only caller, `finalize_task.py:612`, passes
  the verified `expected_head`); its docstring states the two accepted directions.
- The fidelity error (`finalize_task.py:627-632`) becomes, verbatim:
  `f"fidelity check failed for {task_id}: unexpected={report.unexpected} sdd_touched={report.sdd_touched} host_protected={report.host_protected} (only implementation_sha and fix_commits are diffed, a merge commit against its first parent: name this task's own commit or merge commit as implementation_sha, never HEAD when HEAD holds another task's merge or an unrelated commit)"`,
  and when `report.host_protected` is non-empty it appends
  `"; host_protected paths are host-applied agent configuration that no coder commit may change: leave the host commit out of implementation_sha and fix_commits and name the coder's own commit (a review recorded after the host commit is accepted), or, when the task has no coder commit, close it from the host with parrot sdd task close {task_id} {feature_slug} verified and write its Completion Note by hand"`.

**M2 — Flag host-applied targets at decomposition (B), `check_task_graph.py` only.** In `check_graph`, after the
`exclusive-without-notes` block: for each task, the declared paths (`_Task.files`) that `is_protected_agent_config`
flags; when any, and the task's `parallelism_notes` (`_Task.notes`) do not contain the word `host-applied`
(case-insensitive; the author's acknowledgement, as a note naming a creator silences `possible-missing-dependency`), add
`Finding(level="warning", code="host-protected-target", tasks=[tid], message=...)` with the message
`f"{tid} declares host-applied agent configuration ({paths}): no coder seat may write it and finalize refuses a commit that changes it; apply that edit from the host, or say host-applied in parallelism_notes and close the task from the host with parrot sdd task close"`.
The module docstring's Warnings list gains the code. A warning never changes the exit code.

**M3 — Ruff where the engine runs (C).**
- `check_banned_imports` (signature unchanged) resolves `ruff_bin` with `resolve_bin` (lazy import of
  `parrot.flows.dev_loop.sdd_coder.lint.resolve_bin` inside the function, so `fidelity.py`'s module-level import set is
  unchanged). `None` → return exactly
  `["ruff: not installed (not on PATH nor next to the Python interpreter); the merge gate needs it for the TID251 banned-import check: uv pip install 'ruff>=0.4' into the environment that runs parrot-sdd-coder"]`
  without spawning. Otherwise spawn the resolved path; the rest is unchanged (still fails closed on spawn errors and
  exit >= 2, still returns `[]` without spawning when no `.py` file changed).
- `doctor.py` gains `_check_ruff() -> DoctorCheck` named `"sdd: ruff"`, called in `_check_sdd` right after
  `_check_gh()`: lazy `resolve_bin` import (an `ImportError` → `ok=True, informational=True`, detail "sdd-coder modules
  unavailable in this build"); found → `ok=True`, detail `f"ruff found at {path}"`; missing → `ok=False` (not
  informational: every coder merge touching a `.py` file fails without it), detail "ruff not found on PATH or next to the
  Python interpreter; the sdd-coder merge gate fails every .py merge without it", fix "uv pip install 'ruff>=0.4' into
  the environment that runs parrot-sdd-coder (in the ai-parrot workspace, uv sync installs it with the dev group)".
- Root `pyproject.toml` `[dependency-groups] dev` gains `"ruff>=0.4"` (same floor as ai-parrot's `dev` extra).
  `uv.lock` gains exactly the two lines `uv lock` writes for it (workspace root package: `{ name = "ruff" }` in
  `[package.dev-dependencies] dev`, `{ name = "ruff", specifier = ">=0.4" }` in `[package.metadata.requires-dev] dev`).
  `packages/ai-parrot/pyproject.toml` is not changed.

  **Why the worker edits `uv.lock` by hand instead of leaving a host relock (design decision).** A doctor check alone
  leaves the cause in place: `uv sync` removes a hand-installed ruff from the shared venv on its next run, so only
  declaring ruff in the default `dev` group fixes this repository durably. That declaration changes `uv.lock`, and a
  worker sandbox cannot reach PyPI to run `uv lock`. Measured on the host at `48993ee08f`: ruff 0.17.4 is already in the
  lock, so `uv lock` changes exactly those two metadata lines (plus a `revision = 3` → `5` header bump from the host's
  uv 0.13.7, which a hand edit avoids); with the two lines applied by hand, `uv lock --check --offline` exits 0, and with
  the pyproject line alone it exits 1. CI runs `uv lock --check` (`.github/workflows/ci.yml:70`), so a wrong hand edit
  cannot merge unnoticed. Host fallback, only if `uv lock --check` fails at `/sdd-done` (the lock moved on dev):
  `uv lock` then `uv lock --check`, and commit `uv.lock`. The doctor check is added as well, for the environments
  `uv sync` does not manage (downstream installs, a server venv).

### Integration Points
| Point | Change |
|---|---|
| `parrot sdd task finalize` | Accepts a review recorded after the task's commit on the same line (M1); the fidelity error lists `host_protected` and the host path. |
| `parrot sdd task graph` / `/sdd-task` §4b | New warning `host-protected-target` (M2). |
| sdd-coder merge gate (`engine.py:3884`, `:5025`) | Calls `check_banned_imports` unchanged; ruff is now resolved like the lint gate's (M3). |
| `parrot self doctor` (SDD scope) | New check `sdd: ruff` (M3). |
| `uv sync` (workspace) | Installs ruff with the default `dev` group (M3). |

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: review lineage + fidelity message | R7 | `_run_git` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py:109`; `FidelityReport.host_protected` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py:40`. Nothing accepts a review recorded after the implementation: Does NOT Exist a descendant-review rule (query: `grep -rn "is-ancestor" packages/ai-parrot/src/parrot/sdd` → only `finalize_task.py:171` and `:224`, one direction each) | Goal 1-2, AC1-5 | 1 private helper, 1 parameter, message text | ~45 |
| M2: host-protected graph warning | R2 | `is_protected_agent_config` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py:22`; `Finding` — verified: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py:83` | Goal 3, AC6-7 | one loop, one import, one docstring line | ~15 |
| M3: ruff resolution, doctor check, dev group | R2 | `resolve_bin` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py:93`; `DoctorCheck` — verified: `packages/ai-parrot/src/parrot/self_/doctor.py:43`; ruff already locked — `uv.lock:14521` | Goal 4-5, AC8-11 | 1 doctor function, resolution in one function, 1 manifest line, 2 lock lines | ~35 |

Totals: 3 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 0 · new 1 · deferred 3 · est. new LOC ~95

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here goes
  back to the spec; it is not added during implementation.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | helper name, parameter order, the five rules and both message texts fixed in §2 | |
| M2 | yes | code name, suppression word, message and placement fixed in §2 | |
| M3 | yes | resolution call, missing-ruff line, check name, detail/fix texts, manifest and lock lines fixed in §2 | |

### Module 1: review lineage + fidelity message
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py`
- **Responsibility**: bind a review to the task's line of history in either direction (bounded by `expected_head`); make
  the fidelity error name `host_protected` and the host path.
- **Depends on**: existing `_run_git`, `check_fidelity`
- **Tests**: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py  (modifies :181, :223-238, :612, :627-632)
  def _require_review_lineage(
      review_head: str, implementation_sha: str, expected_head: str, repo_root: Path, ref_path: str
  ) -> None:
      """Bind a review to the task's line of history (issue:801b22685410, issue:ff4409b74c35).

      Accepts ``review_head`` when it is an ancestor of (or equal to) ``implementation_sha`` (a later lint commit moved
      HEAD past the review), or when ``implementation_sha`` is an ancestor of ``review_head`` and ``review_head`` is an
      ancestor of (or equal to) ``expected_head`` (the review was recorded after another task's merge or a host commit
      on the same branch).

      Raises:
          InvalidEvidenceError: ``review_head`` is on unrelated history, descends from ``implementation_sha`` outside
              ``expected_head``'s history, or git cannot compare the commits. Every message ends with ``ref_path``.
      """

  def _verify_evidence_refs(  # verified: finalize_task.py:181 — gains expected_head
      durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path, expected_head: str
  ) -> None:
      """(existing contract) ... and a review ``head_sha`` accepted by ``_require_review_lineage``."""
  ```

### Module 2: host-protected graph warning
- **Path**: `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py`
- **Responsibility**: warn when a task declares host-applied agent configuration and does not say it is host-applied.
- **Depends on**: existing `is_protected_agent_config`
- **Tests**: `tests/sdd_scripts/test_check_task_graph.py`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py  (modifies :45 docstring, :70 imports, check_graph before :681)
  from parrot.flows.dev_loop.protected_paths import is_protected_agent_config  # verified: protected_paths.py:22

  # inside check_graph(), after the exclusive-without-notes block (no new public symbol):
  #   for tid, task in tasks.items():
  #       protected = [p for p in task.files if is_protected_agent_config(p)]
  #       if protected and not re.search(r"\bhost-applied\b", task.notes, re.I):
  #           add(Finding(level="warning", code="host-protected-target", tasks=[tid], message=...))
  ```

### Module 3: ruff resolution, doctor check, dev group
- **Paths**: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py`,
  `packages/ai-parrot/src/parrot/self_/doctor.py`, `pyproject.toml`, `uv.lock`
- **Responsibility**: resolve ruff like the lint gate; report a missing ruff in the merge gate and in doctor; install
  ruff with the workspace `dev` group.
- **Depends on**: existing `resolve_bin`, `DoctorCheck`
- **Tests**: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py`,
  `packages/ai-parrot/tests/self_/test_doctor_sdd.py`
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py  (modifies :93-126; signature unchanged)
  async def check_banned_imports(cwd: str, changed: List[str], *, ruff_bin: str = "ruff") -> List[str]:
      """... ``ruff_bin`` is resolved with ``lint.resolve_bin`` (PATH, then the interpreter's bin directory), the lookup
      the lint gate uses. Fails closed: an unresolvable ruff yields one ``"ruff: not installed ..."`` line naming the
      install, a spawn failure or an exit code >= 2 one ``"ruff: <reason>"`` line. Never raises."""

  # packages/ai-parrot/src/parrot/self_/doctor.py  (new function after _check_gh :552; called in _check_sdd after :404)
  def _check_ruff() -> DoctorCheck:
      """``ruff`` resolvable the way the sdd-coder merge gate resolves it (issue:e6118efc7c50).

      Lazy ``resolve_bin`` import; an ImportError degrades to an informational pass. A missing ruff fails (not
      informational): every coder merge that touches a ``.py`` file fails closed without it."""
  ```

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_review_after_later_merge_accepts_own_merge_commit` | 1 | Two `--no-ff` merges: A's branch changes the declared `src/demo/foo.py` (mA), B's branch adds undeclared `src/demo/bar.py` (mB = HEAD). Review `head_sha = mB`, `implementation_sha = mA`, `expected_head = mB` → finalized. Fails on dev (`not an ancestor`). |
| `test_host_commit_after_coder_commit_finalizes_on_coder_commit` | 1 | Coder commit, then a host commit changing `.claude/commands/demo.md`; review `head_sha` = host commit; `implementation_sha` = coder commit → finalized. Fails on dev. |
| `test_review_descendant_outside_expected_head_is_refused` | 1 | Review head on a side branch that descends from `implementation_sha` but is not merged → `InvalidEvidenceError` matching `not an ancestor of expected_head`; nothing moved. |
| `test_fidelity_failure_names_host_protected` | 1 | The task declares and its commit changes `.claude/commands/demo.md` → message contains `host_protected=['.claude/commands/demo.md']` and `parrot sdd task close`. Fails on dev. |
| `test_host_protected_target_is_warned` | 2 | A task declaring `.claude/commands/x.md` → one `host-protected-target` warning naming the path; exit code unchanged. |
| `test_host_protected_target_silenced_by_host_applied_note` | 2 | Same task with `parallelism_notes` "host-applied: ..." → no such warning; a `.claude/rules/x.md` path never warns. |
| `test_check_banned_imports_missing_ruff_names_the_install` | 3 | `lint.resolve_bin` patched to return `None` → exactly one line starting `ruff: not installed` and containing `ruff>=0.4`. Fails on dev when ruff is installed (dev spawns it and returns `[]`). |
| `test_check_banned_imports_finds_ruff_next_to_interpreter` | 3 | `PATH` emptied; skipped unless ruff sits next to `sys.executable`; a `requests` import is still flagged. Fails on dev (bare name not found). |
| `test_ruff_check_reports_missing_ruff_with_fix` | 3 | `resolve_bin` → `None`: `sdd: ruff` is `ok=False`, not informational, fix names `ruff>=0.4`; → a path: `ok=True`; `_check_sdd(ready_repo)` includes `sdd: ruff` and stays failure-free. |

### Integration Tests
| Test | Description |
|---|---|
| `test_engine_plan_merge.py` (existing) | The merge boundary still flags a banned import through the real ruff after M3. |
| `test_finalize_task.py` (existing) | Every existing lineage, scope and replay scenario stays green, including `test_merge_commit_changed_files_use_first_parent`. |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_finalize_task.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_fidelity.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_plan_merge.py
- packages/ai-parrot/tests/self_/test_doctor_sdd.py
- tests/sdd_scripts/test_check_task_graph.py
markers: none

### Validation Notes
> Run from the feature worktree with `PYTHONPATH=packages/ai-parrot/src` (the shared venv is editable-installed against
> the main checkout). Baseline on dev (`548a164d2d`, code identical to `48993ee08f`): the five files pass (118 tests in
> four of them, 15 in `test_finalize_task.py`). `tests/sdd_scripts/test_check_task_graph.py` imports
> `scripts.sdd.check_task_graph`, the repo-root shim over `parrot.sdd.scripts.check_task_graph`.

---

## 5. Acceptance Criteria

- [ ] AC1 A task whose review `head_sha` descends from its `implementation_sha` and is an ancestor of (or equal to)
      `expected_head` finalizes: the earlier task of two merged ones names its own merge commit while its review names
      the later merge (`test_review_after_later_merge_accepts_own_merge_commit`).
- [ ] AC2 A task whose host commit (changing `.claude/` agent configuration) landed after its coder commit finalizes with
      the coder commit as `implementation_sha` and a review recorded after the host commit
      (`test_host_commit_after_coder_commit_finalizes_on_coder_commit`).
- [ ] AC3 Still refused, before any mutation: a review head on unrelated history, an unknown review head, and a review
      head that descends from `implementation_sha` outside `expected_head`'s history. Still accepted: a review head that
      is an ancestor of `implementation_sha`. The existing lineage tests stay green unchanged.
- [ ] AC4 The fidelity error lists `host_protected`, carries the merge-commit hint, and, when `host_protected` is
      non-empty, names the host path including `parrot sdd task close <task> <slug> verified`.
- [ ] AC5 `_collect_changed_files` is unchanged (`test_merge_commit_changed_files_use_first_parent` green).
- [ ] AC6 `parrot sdd task graph` emits a `host-protected-target` warning for a task declaring a path
      `is_protected_agent_config` flags, unless its `parallelism_notes` contain `host-applied`; other paths never warn;
      the exit code is unchanged.
- [ ] AC7 The `check_task_graph.py` module docstring lists `host-protected-target` under Warnings.
- [ ] AC8 `check_banned_imports` resolves ruff with `lint.resolve_bin` (lazy import) and spawns the resolved path; its
      signature and its no-`.py` short-circuit are unchanged.
- [ ] AC9 An unresolvable ruff yields exactly one line starting `ruff: not installed` that names `ruff>=0.4`; the
      function never raises.
- [ ] AC10 `parrot self doctor` in an SDD repository reports `sdd: ruff`: a missing ruff is a non-informational failure
      whose fix names `ruff>=0.4`; an `ImportError` of the sdd-coder modules is informational.
- [ ] AC11 The root `pyproject.toml` `[dependency-groups] dev` lists `"ruff>=0.4"`; `uv.lock` differs from dev by exactly
      the two lines of §2 M3 (its `revision` header unchanged); `uv lock --check` exits 0 (host check at `/sdd-done`; CI
      runs it too). Host fallback if it fails: `uv lock`, then `uv lock --check`, commit `uv.lock`.
- [ ] AC12 No change to `sdd_coder/engine.py`, `packages/ai-parrot/pyproject.toml` or any worker guidance copy.
- [ ] AC13 Every test in §4 exists, the ones marked "fails on dev" fail without the fix, all Validation Contract files
      pass, and `ruff check` is clean on the changed `.py` files.

---

## 6. Codebase Contract

Verified against `origin/dev` @ `48993ee08f` (target files identical to `548a164d2d`).

### Verified Imports
```python
from parrot.flows.dev_loop.protected_paths import is_protected_agent_config  # protected_paths.py:22 (stdlib-only module)
from parrot.flows.dev_loop.sdd_coder.lint import resolve_bin  # lint.py:93 (lazy, inside functions only)
from parrot.flows.dev_loop.sdd_coder.fidelity import check_fidelity, parse_task_files  # finalize_task.py:49
from parrot.self_ import doctor  # test_doctor_sdd.py:21
from scripts.sdd.check_task_graph import check_graph  # test_check_task_graph.py:8
```

### Existing Class Signatures
```python
# packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py
class InvalidEvidenceError(FinalizeTaskError):  # :71, error_code = "invalid_input"
def _run_git(args: Sequence[str], *, cwd: Path, env: dict[str, str] | None = None, check: bool = True)
    -> subprocess.CompletedProcess[str]  # :109
def _require_in_history(label: str, sha: str, expected_head: str, repo_root: Path) -> None  # :158 (TaskEvidenceStaleError)
def _verify_evidence_refs(durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path) -> None  # :181
    # lineage check :223-238; validation refs loop :240
def _collect_changed_files(repo_root: Path, implementation_sha: str, fix_commits: Iterable[str]) -> list[str]  # :290
def finalize_task(*, evidence: TaskCompletionEvidence, worktree: Path, expected_head: str) -> dict[str, object]  # :577
    # _validate_expected_head :588; _verify_evidence_refs call :612; fidelity error :627-632
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py
class FidelityReport(BaseModel):  # :32; host_protected: List[str] :40
def check_fidelity(expected: List[str], changed: List[str]) -> FidelityReport  # :70
async def check_banned_imports(cwd: str, changed: List[str], *, ruff_bin: str = "ruff") -> List[str]  # :93
# packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py
def is_protected_agent_config(path: str) -> bool  # :22 (.claude/agents|commands|hooks|skills|workflows/, settings*.json)
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/lint.py
def resolve_bin(name: str) -> Optional[str]  # :93 (shutil.which, then Path(sys.executable).parent / name)
# packages/ai-parrot/src/parrot/flows/dev_loop/procs.py
SPAWN_FAILED_RC: int = 127  # :33
async def run_bounded(argv, *, cwd=None, timeout_s=..., env=None, input_text=None)  # :93
# packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py
class Finding(BaseModel):  # :83 (level, code, tasks, message)
class _Task(BaseModel):  # :107; notes: str :111; files: dict[str, bool] :113
def check_graph(index_path: Path, root: Path) -> GraphReport  # :551; exclusive-without-notes block :669-679
# packages/ai-parrot/src/parrot/self_/doctor.py
class DoctorCheck(BaseModel):  # :43 (name, ok, detail, fix, informational)
def _check_sdd(root: Path) -> list[DoctorCheck]  # :392; checks.append(_check_gh()) :404
def _check_gh() -> DoctorCheck  # :552
# packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/optimization_models.py
class ReviewArtifact(OptimizationModel):  # :134; head_sha: str (full sha)
# review producers (read only): engine.py:3186-3199 (coder_record_review), review_checkpoint.py:133 (head_sha = HEAD)
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_require_review_lineage` | `_run_git(["merge-base", "--is-ancestor", a, b], check=False)` | call | `finalize_task.py:171`, `:223-227` |
| `host-protected-target` | `is_protected_agent_config` | import | `protected_paths.py:22` |
| `check_banned_imports` | `resolve_bin` | lazy import | `lint.py:93` |
| `_check_ruff` | `_check_sdd` | call after `_check_gh()` | `doctor.py:404` |

### Does NOT Exist (Anti-Hallucination)
- ~~a review-lineage rule that accepts a `head_sha` descending from `implementation_sha`~~ — the only `is-ancestor`
  checks under `parrot/sdd` are `finalize_task.py:171` and `:224`.
- ~~`_require_review_lineage`~~, ~~`_check_ruff`~~, ~~the `host-protected-target` code~~ — added here.
- ~~a ruff check in `parrot.self_.doctor`~~ (no "ruff" string in `doctor.py`); ~~ruff in the root `[dependency-groups] dev`~~.
- ~~an evidence field for host commits~~ on `TaskCompletionEvidence` (`optimization_models.py:244`); do not add one.
- ~~a `parrot sdd task finalize --host` option~~; do not add one.

### Edit Sites (Blueprint Anchors)

Verified against: `48993ee08f`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `def _verify_evidence_refs(durable_root: Path, evidence: TaskCompletionEvidence, repo_root: Path) -> None:` | `finalize_task.py:181` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `["merge-base", "--is-ancestor", review_artifact.head_sha, evidence.implementation_sha],` | `finalize_task.py:224` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `_verify_evidence_refs(durable_root, evidence, repo_root)` | `finalize_task.py:612` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/finalize_task.py` | MODIFY | `f"fidelity check failed for {evidence.task_id}: unexpected={report.unexpected} "` | `finalize_task.py:629` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `from parrot.sdd.config import SddConfigError, load_sdd_config` | `check_task_graph.py:70` | 1 |
| `packages/ai-parrot/src/parrot/sdd/scripts/check_task_graph.py` | MODIFY | `test_command = load_sdd_config(root).test_command` (insert the loop above the `try:` at :681) | `check_task_graph.py:682` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/fidelity.py` | MODIFY | `rc, out, err = await run_bounded(` | `fidelity.py:108` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `checks.append(_check_gh())` | `doctor.py:404` | 1 |
| `packages/ai-parrot/src/parrot/self_/doctor.py` | MODIFY | `def _sdd_status(root: Path) -> dict[str, Any] | None:` (insert `_check_ruff` above it) | `doctor.py:566` | 1 |
| `pyproject.toml` | MODIFY | `"pytest-timeout>=2.3",` | `pyproject.toml:77` | 1 |
| `uv.lock` | MODIFY | `{ name = "pytest-xdist" },` | `uv.lock:2597` | 1 |
| `uv.lock` | MODIFY | `{ name = "pytest-xdist", specifier = "==3.3.1" },` | `uv.lock:2644` | 1 |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Lineage checks use `_run_git([...], cwd=repo_root, check=False)` and branch on `returncode` 0 / 1 / other, as
  `_require_in_history` (`finalize_task.py:158-178`) does; validation-time errors are `InvalidEvidenceError` (exit 2).
- Graph findings follow the existing `add(Finding(...))` blocks; a note that acknowledges the condition silences the
  warning, as for `possible-missing-dependency` (`check_task_graph.py:640-645`).
- Doctor checks never raise and import `parrot.sdd.*` / sdd-coder modules lazily (`_check_project_conventions`,
  `doctor.py:479-494`).
- Ledger linkage: M1 ← 801b22685410, 082ff53dccfa, 30d89e58b90c, 2dbafd651d08, ff4409b74c35; M2 ← 2dbafd651d08;
  M3 ← e6118efc7c50. Each task carries one `**Discovered-from**` line per issue.

### Known Risks / Gotchas
- `implementation_sha` must still be an ancestor of `expected_head` (`_validate_expected_head`, unchanged), and
  `fix_commits` named by the review must still be in the evidence: M1 only widens the review-head rule.
- Finalize diffs only the commits the evidence names. A worker that names a lint commit stacked on the merge as
  `implementation_sha` gets a narrower check; the M1 message says to name the task's own commit or merge commit.
- `test_doctor_sdd.py`'s `ready_repo` fixture patches `shutil.which` (the shared module object, `:58-62`), so
  `resolve_bin` finds `/usr/bin/ruff` there and `test_ready_repo_has_no_sdd_failures` stays green without a new stub.
- `tests/sdd_scripts/test_check_task_graph.py` is a root-level test file; run it from the repo root.
- `uv.lock` anchors move if someone relocks dev first: re-run `grep -c` on both anchors; with a count other than 1, fall
  back to the host relock of AC11.
- FEAT-1047 (unmerged) edits `engine.py`, the worker guidance copies and `test_engine_plan_merge.py`; this feature edits
  none of them (the test file is a validation target only).

### External Dependencies
| Package | Version | Reason |
|---|---|---|
| `ruff` | `>=0.4` | already declared (`packages/ai-parrot/pyproject.toml:903`) and locked (0.17.4); M3 adds it to the workspace `dev` group |

---

## Worktree Strategy
- Isolation: one feature worktree (`feat-FEAT-1052-scripts-finalize-task-fixes`); the sdd-coder engine gives each task its
  own sub-worktree.
- Module dependency graph: none. M1 (`finalize_task.py`), M2 (`check_task_graph.py`) and M3 (`fidelity.py`, `doctor.py`,
  `pyproject.toml`, `uv.lock`) share no file and no new symbol; `finalize_task.py` imports `check_fidelity` from
  `fidelity.py`, which M3 does not change.
- Shared files: none.
- Exclusive resources: M3 edits the dependency manifest and the lockfile, so its task is `parallel: false`.
- Cross-feature dependencies: none (FEAT-1047 touches none of these files).

## Decisions

## Decision Waivers

## Consequences

<!-- decision-audit: input_digest=sha256:3076e73e5bd3e780400d1226ffba93129cabc511c9b9e747d68848c24328a650 evaluation_digest=sha256:a385245cddbbeec6bf2887fbd7f72775ecd781fa9aba0a534feb3e87114d0598 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/130398150241/scratchpad/g3/clone/sdd/specs/scripts-finalize-task-fixes.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, outputs, sdd-tooling, skills, tools
- Unmapped tags: fidelity, finalize, ledger-fix, ruff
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
      "dev-loop",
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
      "fidelity",
      "finalize",
      "ledger-fix",
      "ruff"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/130398150241/scratchpad/g3/clone/sdd/specs/scripts-finalize-task-fixes.spec.md"
    }
  ],
  "evaluation_digest": "sha256:a385245cddbbeec6bf2887fbd7f72775ecd781fa9aba0a534feb3e87114d0598",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:3076e73e5bd3e780400d1226ffba93129cabc511c9b9e747d68848c24328a650",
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

- None blocking. Judgment calls this spec made without an owner round (changeable in review): the second-gap rule is in
  scope (it became a hard block once `446e16489b` landed); the review rule accepts both directions rather than binding
  the review to a merge commit in the engine; ruff joins only the workspace `dev` group (no runtime extra); `uv.lock` is
  edited by hand with the two lines `uv lock` produces; the worker guidance wording waits for FEAT-1047;
  `host-protected-target` is a warning that a `host-applied` note silences.

---

## 9. Design Research Cross-Check

Status: skipped: /sdd-fix delegated authoring. Research: read-only triage against `origin/dev` @ `48993ee08f`, the
offline relock measurement in §2 M3, and the baseline runs in §4 Validation Notes.

---

## 10. Documentation

`docs.policy: none`. Internal tooling behaviour: error texts, one graph warning and one doctor check.

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-19 | /sdd-fix (agent:sdd-fix:650a5e44) | Initial spec from `fixgroup:392cbbbcbe65` |
