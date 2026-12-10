---
type: feature
base_branch: dev
projects: [sdd-tooling, docs]
tags: [sdd-done, sdd-brief, sdd-fix, antigravity, agy, twins, ledger-fix]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/sdd/agy-compatibility.md
---

# Feature Specification: Antigravity twins finish a delegated fix

**Feature ID**: FEAT-991
**Date**: 2026-12-08
**Author**: Claude (`/sdd-fix fixgroup:74bab832a88c`, `agent:sdd-fix:799d5256`)
**Status**: approved
**Target version**: next dev release

---

## 1. Motivation & Business Requirements

### Problem Statement

Ledger issue `issue:95aadeff7ce0` (`feature_gap`, `major`, discovered by the FEAT-965 code review):

1. **`.agent/workflows/sdd-done.md` has no Brief Lane.** The Antigravity (agy) `/sdd-done` twin is a
   hand-maintained copy that predates FEAT-698. It resolves only `sdd/tasks/index/*.json`, so
   `/sdd-done <KEY>` for a `fix-*` / `hotfix-*` brief finds nothing, and the FEAT-965 `ledger_issues` /
   `claim_actor` close never runs. After FEAT-965 the agy `/sdd-fix` twin hands delegated Fast-lane groups to a
   mini-brief and to `/sdd-done <KEY>`, so on agy those claims are never closed or released.
   `tests/sdd_scripts/test_sdd_done_brief_contract.py` checks only the Claude and Codex twins.
2. **`.agent/workflows/sdd-brief.md` step 12 launches nothing.** The text says "launch the worker yourself,
   detached", but the twin test (`tests/sdd_scripts/test_sdd_brief_twin_contract.py`) swaps the launch
   command for a manual `Open <wt> in agy and ask: …` line. The next sentence then expects a tmux session.

Verified on `origin/dev` (2026-12-08):

- The agy `/sdd-done` twin (966 lines) lacks everything the Claude command (1024 lines) gained since FEAT-698:
  `### 2b. Brief Lane (FEAT-698)`, the Step 8 `--merge`-into-`$HOTFIX_BASE` refusal, the **Brief ledger close**
  in Step 9.2, `IN_WORKTREE` support (Step 1), and the `pre_pr` / `post_pr` closeout hooks (§4.8, §9.3). It still
  carries `--resolve-jira` and `### 10. Transition Jira Ticket`, which TASK-4870 (`a6c7f56188`, "wire closeout
  hooks into both sdd-done twins; remove --resolve-jira") removed from the Claude and Codex twins only.
  The agy twin also still says `/sdd-done` "NEVER opens a PR against" the hotfix base, which contradicts
  FEAT-698: the Brief Lane opens that PR.
- `parrot sdd launch worker` accepts `--host google` together with `--tmux --detach`
  (`packages/ai-parrot/src/parrot/sdd/launch_cli.py`; `feature_launcher._launch` passes `--host google` to the
  tmux child). The Google autopilot already uses it (`parrot sdd launch worker "$FEAT_ID" --host google`,
  asserted by `packages/ai-parrot/tests/sdd/test_agy_agents.py`), and `wiki/sdd-tooling/sdd/agy-compatibility.md`
  names it the only supported unattended agy worker.
- The agy `/sdd-fix` twin runs `parrot sdd launch worker … --tmux --detach` without `--host`, so from an agy
  session it starts a **Claude** worker unless `PARROT_SDD_HOST=google` happens to be exported.

### Goals

- G1: The agy `/sdd-done` twin is a deterministic derivative of the Claude command, as the agy `/sdd-brief` twin
  already is. It inherits the Brief Lane, the FEAT-965 fix-group close, the FEAT-698 hotfix-PR rule, and every
  later change, and a parity test keeps it from drifting again.
- G2: The agy twins that delegate (`/sdd-brief` step 12, `/sdd-fix` step 5 and step 7) launch an agy worker:
  `parrot sdd launch worker <KEY> --host google --tmux --detach`.
- G3: The documentation page for agy says how a delegated brief or fix runs and closes on agy.

### Non-Goals (explicitly out of scope)

- Any change to the Claude (`.claude/commands/*`) or Codex (`.agents/skills/*`) twins.
- Any code change to `parrot sdd launch worker`, `feature_launcher` or `PARROT_SDD_HOST` handling.
- Keeping `--resolve-jira` on agy. Claude and Codex dropped it in TASK-4870, and the agy twin follows them.
- The pre-existing `packages/ai-parrot/tests/sdd/test_installer.py` failures on `origin/dev`
  (`test_sdd_flow_in_foreign_repo[*]` → `issue:b7e1ccac4844`; `test_agy_contract_repo_copy_matches_package` →
  `issue:4e7d92a4b05e`).

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:6fe09583253ffc407e8d4ff640c18ee30e25918855219a5badcc0bfd234c5f08 evaluation_digest=sha256:f9f660cecaa4a05c6a1d8134c03e427a9a670cc3bfc3afd37a1beff9f95bf283 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

All three changes are text changes to agy twin documents, their packaged copies, and the tests that pin them.

**D1 — agy `/sdd-done` = Claude body + one host adaptation.** The new `.agent/workflows/sdd-done.md` is exactly:

```text
---
description: <the `description:` value of .claude/commands/sdd-done.md, verbatim>
---

<the body of .claude/commands/sdd-done.md: everything after its closing frontmatter `---` line,
 leading newlines stripped>
```

It has one replacement, the only Claude-specific line in the body (the closeout-hooks agent loop, §4.8):

| Claude (`.claude/commands/sdd-done.md`) | agy (`.agent/workflows/sdd-done.md`) |
|---|---|
| ``1. Launch it: `Agent(subagent_type=<agent>, prompt=<prompt>)`.`` | ``1. Launch it: ask the `<agent>` subagent to run `<prompt>`.`` |

No `model:` key goes into the agy frontmatter, because agy frontmatter carries only `description:`.
This drops `--resolve-jira` / Step 10 and the "must run from the main repo, not inside a worktree" abort on agy,
as Claude did. A dry run on a baseline tree of `origin/dev` 149588a515 passed all 150 tests in the current agy-twin
suites (§4 regression list) with this rebuild.

Rejected alternative: port only §2b and its step 8 / 9.2 hooks into the old agy text. The Brief Lane depends on
`$WORKTREES_DIR` / `IN_WORKTREE` (Step 1) and on the FEAT-698 hotfix-PR rule, both of which the old agy text lacks
or contradicts. A partial port would add a fourth variant of the procedure and keep the drift that caused this issue.

**D2 — agy launches with `--host google`.** Each delegated launch in an agy twin adds `--host google` before
`--tmux --detach`:

| File | Claude text (unchanged) | agy text |
|---|---|---|
| `.agent/workflows/sdd-brief.md` step 12 (fenced) | `parrot sdd launch worker <KEY> --tmux --detach` | `parrot sdd launch worker <KEY> --host google --tmux --detach` |
| `.agent/workflows/sdd-brief.md` Output | `` `parrot sdd launch worker <KEY> --tmux --detach`, `` | `` `parrot sdd launch worker <KEY> --host google --tmux --detach`, `` |
| `.agent/workflows/sdd-fix.md` step 5 Fast lane | `parrot sdd launch worker <issue-short-id> --tmux --detach` | `parrot sdd launch worker <issue-short-id> --host google --tmux --detach` |
| `.agent/workflows/sdd-fix.md` step 5 SDD lane | `parrot sdd launch worker FEAT-<NNN> --tmux --detach` | `parrot sdd launch worker FEAT-<NNN> --host google --tmux --detach` |
| `.agent/workflows/sdd-fix.md` step 7 launch failure | `parrot sdd launch worker … --tmux --detach` | `parrot sdd launch worker … --host google --tmux --detach` |

The step 12 fence of the agy `/sdd-brief` stays ```` ```bash ````: it is a command again, not a manual `text` note.
The rest of step 12 ("print the tmux session it names", the `tmux`-missing fallback, `launch pending`) is already
right once the command really launches. The agy `/sdd-brief` stays the Claude text with exactly these two
replacements. The agy `/sdd-fix` body stays identical to Claude/Codex apart from its existing host adaptations
plus this one.

### Component Diagram

```text
.claude/commands/sdd-done.md ──(D1: fm swap + 1 line)──▶ .agent/workflows/sdd-done.md ──check_asset_sync──▶ _assets/agent/workflows/sdd-done.md
.claude/commands/sdd-brief.md ─(D2: 2 replacements)────▶ .agent/workflows/sdd-brief.md ─check_asset_sync──▶ _assets/agent/workflows/sdd-brief.md
.agent/workflows/sdd-fix.md  ──(D2: 3 in-place edits)──▶ .agent/workflows/sdd-fix.md ───check_asset_sync──▶ _assets/agent/workflows/sdd-fix.md
```

### Integration Points

| Existing component | Integration type | Notes |
|---|---|---|
| `scripts/sdd/check_asset_sync.py --write` | regenerates packaged copies | Maps `.agent/workflows/x` → `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/x`. `manifest.json` stays unchanged (no new entries). |
| `parrot sdd launch worker --host google --tmux --detach` | invoked by agy twin text | Existing CLI. Needs the official `agy`, Bubblewrap and `parrot sdd install --host google` hooks; otherwise the twin's existing `launch pending` path applies. |
| `parrot sdd closeout resolve-issues` | invoked by the inherited Brief Lane | Existing (FEAT-965). |

### Data Models

None.

### New Public Interfaces

None.

---

## 3. Module Breakdown

### Module 1: agy `/sdd-done` as a Claude derivative (D1)

- **Files**: `.agent/workflows/sdd-done.md` (rewrite), `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md`
  (regenerated with `python scripts/sdd/check_asset_sync.py --write`), `tests/sdd_scripts/test_sdd_done_brief_contract.py` (extend).
- **Build**: generate the file from the Claude command as D1 specifies. Prefer a short throwaway Python snippet
  over a hand edit, so that the result is byte-exact. Then run `check_asset_sync.py --write`.
- **Tests** (add to `test_sdd_done_brief_contract.py`, with `_AGY = _ROOT / ".agent/workflows/sdd-done.md"`):
  - `test_agy_twin_is_claude_derivative`: rebuild the expected text from `_DOC` exactly as D1 specifies and
    assert equality with the agy file. Also assert that the agy file starts with `"---\ndescription:"`, that its
    frontmatter has no `model:` line, and that `Agent(subagent_type` is absent.
  - `test_agy_twin_has_brief_lane_and_fix_group_close`: the agy file contains `### 2b. Brief Lane (FEAT-698)`,
    `ledger_issues`, `claim_actor`, `resolve-issues`, `**Brief ledger close`, and
    `"$BASE_BRANCH" == "$HOTFIX_BASE" && "$MERGE_FLAG" == "--merge"`. It contains no `--resolve-jira`.
- **Depends on**: none.

### Module 2: agy delegated launches use `--host google` (D2)

- **Files**: `.agent/workflows/sdd-brief.md`, `.agent/workflows/sdd-fix.md`, their packaged copies
  `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` and
  `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` (regenerated),
  `tests/sdd_scripts/test_sdd_brief_twin_contract.py`, `tests/sdd/test_ledger_workflow_twins.py`.
- **Build**: apply the five replacements of the D2 table, then run `check_asset_sync.py --write`.
- **Tests**:
  - `test_sdd_brief_twin_contract.py::test_agy_preserves_full_procedure_with_native_handoff`: the two
    `.replace(...)` targets become the `--host google` strings of D2, with a `bash` fence for the first. Also
    assert that `"Open <wt> in agy"` is absent and that `"parrot sdd launch worker <KEY> --host google --tmux --detach"`
    is in the agy file.
  - `test_ledger_workflow_twins.py::TestFixTwins::test_complete_procedure_is_identical_across_hosts`: normalise
    the D2 host adaptation before comparing, with `body.replace(" --host google --tmux --detach", " --tmux --detach")`.
    Extend the comment that lists the allowed host adaptations to name it.
  - `TestFixTwins::test_all_twins_delegate_to_a_detached_worker`: the two `parrot sdd launch worker … --tmux --detach`
    tokens are checked per host. Claude and Codex keep the current strings. The agy twin must carry the
    `--host google --tmux --detach` forms, and must not carry `launch worker <issue-short-id> --tmux` or
    `launch worker FEAT-<NNN> --tmux` without the host.
- **Depends on**: none (disjoint files from Module 1. `check_asset_sync --write` rewrites only the copies of
  changed sources).

### Module 3: documentation (G3)

- **Files**: `wiki/sdd-tooling/sdd/agy-compatibility.md`, `packages/ai-parrot/tests/sdd/test_agy_compat_docs.py`.
- **Build**: add a short `## Delegated briefs and fixes` section before `## Gotchas`. It says that the agy
  `/sdd-brief` and `/sdd-fix` twins launch `parrot sdd launch worker <KEY> --host google --tmux --detach`, and
  that `/sdd-done <KEY>` (Brief Lane) closes the brief's ledger issues with the recorded `claim_actor` after the
  merge. It also says that the agy `/sdd-done` twin is generated from the Claude command, so it has the same
  steps, and that a failed launch leaves the brief and the claim in place (`launch pending`).
- **Tests**: add `test_page_names_delegated_handoff` to `test_agy_compat_docs.py`. It asserts that the page
  contains `--host google --tmux --detach`, `/sdd-done <KEY>` and `claim_actor`.
- **Depends on**: none.

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_agy_twin_is_claude_derivative` | M1 | agy `/sdd-done` == D1 rebuild of the Claude command (frontmatter swap + one line) |
| `test_agy_twin_has_brief_lane_and_fix_group_close` | M1 | Brief Lane, fix-group close and hotfix-merge refusal present; `--resolve-jira` gone |
| `test_agy_preserves_full_procedure_with_native_handoff` (updated) | M2 | agy `/sdd-brief` == Claude text with the two `--host google` replacements |
| `TestFixTwins::test_complete_procedure_is_identical_across_hosts` (updated) | M2 | identical bodies after normalising the `--host google` adaptation |
| `TestFixTwins::test_all_twins_delegate_to_a_detached_worker` (updated) | M2 | per-host launch tokens |
| `test_page_names_delegated_handoff` | M3 | the agy page documents the delegated hand-off |

### Integration Tests

| Test | Description |
|---|---|
| `tests/sdd_scripts/test_check_asset_sync.py` (existing) | packaged copies match their sources |
| `tests/sdd/test_ledger_workflow_twins.py::TestDoneTwins` (existing) | done-twin ledger token parity still holds |

### Validation Contract

tests:
- tests/sdd_scripts/test_sdd_done_brief_contract.py
- tests/sdd_scripts/test_sdd_brief_twin_contract.py
- tests/sdd/test_ledger_workflow_twins.py
- tests/sdd_scripts/test_check_asset_sync.py
- tests/sdd_scripts/test_command_contracts.py
- tests/sdd_scripts/test_feat699_doc_contract.py
- tests/sdd_scripts/test_feat709_doc_contract.py
- tests/sdd_scripts/test_techwiki_closeout_contract.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_done_optimization_contract.py
- packages/ai-parrot/tests/sdd/test_test_command_fallback.py
- packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py
- packages/ai-parrot/tests/sdd/test_agy_compat_docs.py
- packages/ai-parrot/tests/sdd/test_no_repo_script_refs.py
markers: none

### Validation Notes

> Run from the feature worktree with `PYTHONPATH` set to every `packages/*/src` of the worktree (the shared venv
> is editable-installed against the main checkout). `packages/ai-parrot/tests/sdd/test_installer.py` is left out
> on purpose: four of its tests already fail on `origin/dev` (`issue:b7e1ccac4844`, `issue:4e7d92a4b05e`), and
> this feature does not change them.

### Test Data / Fixtures

None. Every test reads the repository files relative to its own `__file__`, never the process CWD.

---

## 5. Acceptance Criteria

- [ ] AC1: `.agent/workflows/sdd-done.md` is byte-identical to the D1 rebuild of `.claude/commands/sdd-done.md`
      (`test_agy_twin_is_claude_derivative`).
- [ ] AC2: The agy `/sdd-done` contains `### 2b. Brief Lane (FEAT-698)`, `ledger_issues`, `claim_actor`,
      `resolve-issues`, `**Brief ledger close` and the `--merge`-into-`$HOTFIX_BASE` refusal. It contains no
      `--resolve-jira` and no `Agent(subagent_type`.
- [ ] AC3: The agy `/sdd-brief` equals the Claude text with exactly the two D2 replacements. It contains no
      `Open <wt> in agy`.
- [ ] AC4: All three delegated launches in the agy `/sdd-fix` carry `--host google --tmux --detach`. Otherwise its
      body stays identical to the Claude and Codex twins under the normalisation of `TestFixTwins`.
- [ ] AC5: `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/{sdd-done,sdd-brief,sdd-fix}.md` match their
      sources, `test_check_asset_sync.py` passes, and `_assets/manifest.json` is unchanged.
- [ ] AC6: `wiki/sdd-tooling/sdd/agy-compatibility.md` documents the delegated hand-off on agy
      (`test_page_names_delegated_handoff`), and `parrot sdd techwiki check` reports the page as `ok`.
- [ ] AC7: `git diff --name-only origin/dev...HEAD` lists no `.claude/commands/*`, `.agents/skills/*` or `*.py` file
      outside `tests/` and `packages/*/tests/`.
- [ ] AC8: Every test in the Validation Contract passes.

---

## 6. Codebase Contract

### Verified Imports

None. The tests use only `pathlib` / `re` / `pytest`, as the files they extend already do. The extended
`packages/ai-parrot/tests/sdd/test_agy_compat_docs.py` already imports
`from parrot.sdd.techwiki.check import evaluate_docs, resolve_docs_policy`.

### Existing Class Signatures

```python
# tests/sdd_scripts/test_sdd_done_brief_contract.py
_ROOT = Path(__file__).resolve().parents[2]
_DOC = _ROOT / ".claude/commands/sdd-done.md"
_TWIN = _ROOT / ".agents/skills/sdd-done/SKILL.md"
def _doc() -> str: ...

# tests/sdd_scripts/test_sdd_brief_twin_contract.py
_CLAUDE = _ROOT / ".claude/commands/sdd-brief.md"
_AGY = _ROOT / ".agent/workflows/sdd-brief.md"
def test_agy_preserves_full_procedure_with_native_handoff() -> None: ...   # L39-L52

# tests/sdd/test_ledger_workflow_twins.py
_WORKTREE_ROOT = Path(__file__).resolve().parents[2]
def read_workflow_file(path: str) -> str: ...
class TestFixTwins:                                                         # L210
    CLAUDE = ".claude/commands/sdd-fix.md"
    ANTIGRAVITY = ".agent/workflows/sdd-fix.md"
    CODEX = ".agents/skills/sdd-fix/SKILL.md"
    ALL = (CLAUDE, ANTIGRAVITY, CODEX)
    def test_complete_procedure_is_identical_across_hosts(self) -> None: ...  # L218
    def test_all_twins_delegate_to_a_detached_worker(self): ...               # L233

# packages/ai-parrot/tests/sdd/test_agy_compat_docs.py
REPO_ROOT = Path(__file__).resolve().parents[4]
PAGE = REPO_ROOT / "wiki/sdd-tooling/sdd/agy-compatibility.md"
def test_page_names_operator_facts() -> None: ...
```

### Integration Points

| New code | Connects to | Via | Verified at |
|---|---|---|---|
| agy `/sdd-brief` / `/sdd-fix` text | `parrot sdd launch worker --host google --tmux --detach` | CLI | `packages/ai-parrot/src/parrot/sdd/launch_cli.py` (`_host_option`, `worker`) |
| agy `/sdd-done` Brief Lane | `parrot sdd closeout resolve-issues` | CLI | `.claude/commands/sdd-done.md` §2b (inherited text) |
| packaged copies | `scripts/sdd/check_asset_sync.py --write` | script | `.agent/workflows/x` → `_assets/agent/workflows/x` |

### Does NOT Exist (Anti-Hallucination)

- ~~`.agent/workflows/sdd-done.md` § `2b. Brief Lane`~~: absent on `origin/dev` (this feature adds it through D1).
- ~~an agy-twin generator script~~: no script builds `.agent/workflows/*` from the Claude commands. The parity
  tests are the only mechanism, so build the file by hand or with a throwaway snippet, not with a new script.
- ~~`PARROT_SDD_HOST` set automatically inside agy sessions~~: nothing exports it, which is why D2 spells out `--host google`.
- ~~`--resolve-jira` in the Claude or Codex `/sdd-done`~~: removed by TASK-4870.

### Edit Sites (Blueprint Anchors)

| File | Anchor | Change |
|---|---|---|
| `.claude/commands/sdd-done.md` | ``1. Launch it: `Agent(subagent_type=<agent>, prompt=<prompt>)`.`` (exactly once, §4.8) | source line for the D1 replacement (read only) |
| `.agent/workflows/sdd-done.md` | whole file | rewritten per D1 |
| `.agent/workflows/sdd-brief.md` | ```` ```text\nOpen <wt> in agy and ask: Use the sdd-worker subagent to implement <KEY>.\n``` ```` (step 12) | → ```` ```bash\nparrot sdd launch worker <KEY> --host google --tmux --detach\n``` ```` |
| `.agent/workflows/sdd-brief.md` | ``open `<wt>` in agy and ask the `sdd-worker` subagent to implement `<KEY>`,`` (Output) | → `` `parrot sdd launch worker <KEY> --host google --tmux --detach`, `` |
| `.agent/workflows/sdd-fix.md` | `parrot sdd launch worker <issue-short-id> --tmux --detach` / `parrot sdd launch worker FEAT-<NNN> --tmux --detach` / `parrot sdd launch worker … --tmux --detach` | insert `--host google ` before `--tmux` (three sites) |
| `tests/sdd_scripts/test_sdd_brief_twin_contract.py` | `test_agy_preserves_full_procedure_with_native_handoff` | new replacement targets |
| `tests/sdd/test_ledger_workflow_twins.py` | `TestFixTwins` L218 / L233 | normalisation + per-host tokens |
| `wiki/sdd-tooling/sdd/agy-compatibility.md` | before `## Gotchas` | new `## Delegated briefs and fixes` section |

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- The agy `/sdd-brief` twin and its test (`test_agy_preserves_full_procedure_with_native_handoff`) are the
  template for D1: agy frontmatter, then the Claude text with a declared, minimal replacement list, pinned by an
  exact-equality test.
- Each task that edits a shipped twin runs `python scripts/sdd/check_asset_sync.py --write` and declares its exact
  `_assets/...` paths, so every intermediate merge stays green.

### Known Risks / Gotchas

- **Agy users lose `--resolve-jira`.** This is intended (Claude/Codex parity since TASK-4870). Mention it in the
  PR body.
- **An agy-hosted `parrot sdd launch worker --host google` can fail** (snap `agy`, missing Bubblewrap, missing
  `parrot sdd install --host google` hooks). The twins' existing launch-failure path keeps the brief and the
  claim, prints the command, and reports `launch pending`. No new handling is needed.
- **Worktree imports.** Run the tests with `PYTHONPATH` set to the worktree's `packages/*/src`. A bare `pytest`
  reads the main checkout's files only for tests that import `parrot`. The doc tests resolve paths from
  `__file__` and read the worktree.
- `.agent/` (singular) is not on the native-sandbox deny list, and `_assets/` is not either. The worker may write
  both. `.claude/commands/*` and `.agents/skills/*` are not touched.

### External Dependencies

None.

---

## Consequences

<!-- decision-audit: input_digest=sha256:6fe09583253ffc407e8d4ff640c18ee30e25918855219a5badcc0bfd234c5f08 evaluation_digest=sha256:f9f660cecaa4a05c6a1d8134c03e427a9a670cc3bfc3afd37a1beff9f95bf283 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /tmp/claude-1000/s/269149040406/scratchpad/dev-clone/sdd/specs/fixgroup-74bab832a88c.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: sdd-tooling
- Unmapped tags: agy, antigravity, ledger-fix, sdd-brief, sdd-done, sdd-fix, twins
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
      "sdd-tooling"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "agy",
      "antigravity",
      "ledger-fix",
      "sdd-brief",
      "sdd-done",
      "sdd-fix",
      "twins"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/tmp/claude-1000/s/269149040406/scratchpad/dev-clone/sdd/specs/fixgroup-74bab832a88c.spec.md"
    }
  ],
  "evaluation_digest": "sha256:f9f660cecaa4a05c6a1d8134c03e427a9a670cc3bfc3afd37a1beff9f95bf283",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:6fe09583253ffc407e8d4ff640c18ee30e25918855219a5badcc0bfd234c5f08",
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

- [x] Should the agy `/sdd-brief` twin run `parrot sdd launch worker` with `--tmux --detach` (the question
      `issue:95aadeff7ce0` leaves open)? — *Resolved*: yes, with `--host google`. The CLI supports it, the agy
      compatibility page names it the supported unattended agy worker, and the Google autopilot already uses it.
      The same decision applies to the agy `/sdd-fix` launches.
- [x] Port only the Brief Lane, or regenerate the whole agy `/sdd-done`? — *Resolved*: regenerate (D1). Rationale
      in §2.

---

## 9. Design Research Cross-Check

> Model: — · Status: skipped (no accepted exploration document; spec authored from ledger issue
> `issue:95aadeff7ce0` by `/sdd-fix`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/sdd/agy-compatibility.md` — update: new `## Delegated briefs and fixes` section (M3).
- **API modules**: none (no Python module changes).

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-08 | Claude (`/sdd-fix`) | Initial spec from `issue:95aadeff7ce0` |

### Amendment 2026-12-08 — review follow-ups (owner request: "fix all issues starting from the critical")

- `issue:765cbaf5acd3`: when the launcher refuses `--host google` over configured network domains, the agy
  `/sdd-brief` and `/sdd-fix` twins run the same command once without `--host google` (a Claude worker, which
  enforces the domains). D2 and AC4 keep `--host google` as the first attempt. No launcher code changes.
- `issue:55f328d99b04`: agy `/sdd-task` and `sdd-autopilot` launches also use `--host google`, with the same fallback.
- `issue:bafcd461ab48`: the third `/sdd-fix` launch site is pinned by a test.
- `issue:5bdb1a52331f`: D1 gains a second declared replacement (the background-command note). The Claude command
  is unchanged.
