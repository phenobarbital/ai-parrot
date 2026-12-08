# TASK-6244: Documentation — wiki/sdd-tooling/sdd/agy-compatibility.md

**Feature**: FEAT-991 — Antigravity twins finish a delegated fix
**Spec**: `sdd/specs/fixgroup-74bab832a88c.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 3, §10 (`docs.policy: required`), AC6. The agy compatibility page explains how to launch an
unattended agy worker, but not how a delegated brief or fix runs and closes on agy. After FEAT-991 the agy
`/sdd-brief` and `/sdd-fix` twins launch `parrot sdd launch worker <KEY> --host google --tmux --detach`
(TASK-6243). The agy `/sdd-done` twin is generated from the Claude command, so it has the Brief Lane and closes
the brief's ledger issues with the recorded `claim_actor` (TASK-6242). This task adds a short section that says so.

---

## Scope

- Add a `## Delegated briefs and fixes` section to `wiki/sdd-tooling/sdd/agy-compatibility.md`, directly before
  `## Gotchas`.
- Add `test_page_names_delegated_handoff` to `packages/ai-parrot/tests/sdd/test_agy_compat_docs.py`.

**NOT in scope**: the twin documents themselves (TASK-6242, TASK-6243); `docs/sdd/AGY.md` and its packaged copy
(stale copy tracked separately as `issue:4e7d92a4b05e`); any other wiki page.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `wiki/sdd-tooling/sdd/agy-compatibility.md` | MODIFY | new `## Delegated briefs and fixes` section before `## Gotchas` |
| `packages/ai-parrot/tests/sdd/test_agy_compat_docs.py` | MODIFY | append `test_page_names_delegated_handoff` |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from pathlib import Path                                                   # test_agy_compat_docs.py:5
from parrot.sdd.techwiki.check import evaluate_docs, resolve_docs_policy  # test_agy_compat_docs.py:7 (unchanged)
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `wiki/sdd-tooling/sdd/agy-compatibility.md` | `## Gotchas` | 56 | 1 |
| `wiki/sdd-tooling/sdd/agy-compatibility.md` | frontmatter `title: SDD on Google Antigravity (agy)` (keep unchanged) | 2 | 1 |
| `packages/ai-parrot/tests/sdd/test_agy_compat_docs.py` | `def test_page_names_operator_facts() -> None:` (last test; file ends at 30) | 20 | 1 |

```python
# packages/ai-parrot/tests/sdd/test_agy_compat_docs.py (existing module-level names)
REPO_ROOT = Path(__file__).resolve().parents[4]
SPEC = REPO_ROOT / "sdd/specs/sdd-agy-compatibility.spec.md"
PAGE = REPO_ROOT / "wiki/sdd-tooling/sdd/agy-compatibility.md"
```

### Does NOT Exist
- ~~a separate wiki page for agy delegation~~: extend the existing agy page and do not create a new one.
- ~~`--host` on `/sdd-done`~~: `/sdd-done` is a host-agnostic procedure. Only `parrot sdd launch worker` takes `--host`.

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "wiki/sdd-tooling/sdd/agy-compatibility.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_agy_compat_docs.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Keep the page's frontmatter and every existing section unchanged. Only insert the new section.
- Describe behaviour, not the task history: no TASK ids in the page. FEAT-991 may be mentioned once.
- The existing tests in `test_agy_compat_docs.py` must keep passing. `test_spec_documentation_decision_is_ok`
  checks FEAT-847's spec and is unaffected.
- Run tests with `PYTHONPATH` set to every `packages/*/src` of the worktree, because the test imports `parrot`.

---

## Implementation Blueprint

### Steps (in order)
1. Insert the section, because AC6 requires the page to document the agy hand-off.
2. Append the test, because it pins the facts operators rely on.
3. Run the Validation Command and `parrot sdd techwiki check --spec sdd/specs/fixgroup-74bab832a88c.spec.md --root .`,
   then commit only the two listed files.

### `wiki/sdd-tooling/sdd/agy-compatibility.md` (MODIFY)
~~~markdown
<!-- occurrences: 1 (verified: grep -c '## Gotchas' wiki/sdd-tooling/sdd/agy-compatibility.md)
     BEFORE — insert above `## Gotchas` (verified: wiki/sdd-tooling/sdd/agy-compatibility.md:56), followed by a blank line: -->
## Delegated briefs and fixes

The agy `/sdd-brief` and `/sdd-fix` twins hand the implementation to a detached agy worker, the way the Claude
twins hand it to a Claude worker:

```bash
parrot sdd launch worker <KEY> --host google --tmux --detach
```

`<KEY>` is the brief key, or `FEAT-<NNN>` for an SDD-lane fix group. The session prints the tmux session name and
ends. When the worker is done, run `/sdd-done <KEY>`. Its Brief Lane opens the PR, and once the merge is
confirmed it closes every issue in the brief's `ledger_issues` with the recorded `claim_actor`. The agy
`/sdd-done` twin is generated from the Claude command: only the frontmatter and the closeout-hook subagent line
differ, so both hosts run the same steps (FEAT-991).

<!-- FILL IN: one closing sentence on a failed launch, bounded by the twins' wording: the brief and the ledger
     claim stay in place, and the session prints the command and reports `launch pending` (for example when the
     snap `agy` is installed, Bubblewrap is missing, or `parrot sdd install --host google` was not run). -->
~~~
**Why**: operators reading the agy page need the hand-off and the close in one place. The command and the
`/sdd-done <KEY>` step match the twins' text exactly, so a reader can copy them.

### `packages/ai-parrot/tests/sdd/test_agy_compat_docs.py` (MODIFY)
```python
# APPEND at end of file (after test_page_names_operator_facts, verified :20, occurrences 1):


def test_page_names_delegated_handoff() -> None:
    """FEAT-991 §10: the page explains how a delegated brief or fix runs and closes on agy."""
    content = PAGE.read_text(encoding="utf-8")
    assert "## Delegated briefs and fixes" in content
    assert "--host google --tmux --detach" in content
    assert "/sdd-done <KEY>" in content
    assert "claim_actor" in content
    assert "launch pending" in content
```
**Why**: pins the five operator facts the new section must carry (spec AC6).

### FILL IN checklist
- [ ] The failed-launch sentence (bounded as noted in the blueprint).
- [ ] `parrot sdd techwiki check` reports the page `ok`.

---

## Acceptance Criteria

- [ ] `wiki/sdd-tooling/sdd/agy-compatibility.md` has a `## Delegated briefs and fixes` section before `## Gotchas`
      that names `parrot sdd launch worker <KEY> --host google --tmux --detach`, `/sdd-done <KEY>`, `ledger_issues`,
      `claim_actor` and `launch pending` (spec AC6).
- [ ] `parrot sdd techwiki check --spec sdd/specs/fixgroup-74bab832a88c.spec.md --root .` reports the page as `ok`.
- [ ] Existing tests in `test_agy_compat_docs.py` still pass.

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_agy_compat_docs.py -q`

---

## Test Specification

See the test block in the blueprint. It is complete as written.

---

## Agent Instructions

1. Work inside the FEAT-991 feature worktree, never on `dev`.
2. Mark the task `in-progress` in `sdd/tasks/index/fixgroup-74bab832a88c.json`.
3. Follow the blueprint, run the Validation Command with `PYTHONPATH` set to the worktree's `packages/*/src`, run the
   techwiki check, and commit only the two listed files:
   `docs(fixgroup-74bab832a88c): TASK-6244 — agy page documents the delegated hand-off`.
4. Close with the worktree-safe close script and fill in the Completion Note.

---

## Completion Note

**Completed by**: sdd-worker (execution c3d6e889-67aa-48f5-8fff-b5a1edac3b77)
**Date**: 2026-12-08
**Notes**: Implementation `b5917dd111d3169eefc477677af2738020c29bee`. Seat: mistral · Backend: nova · Model: mistral.devstral-2-123b · Attempts: 1 · Duration: 77.0s · Tokens: 451865/2212. Review `coder-review:224a43c170334ae6a8540308`: no corrections; merge-tier validation passed (41 + 167 tests).
Closed with `close_task.sh`: `parrot sdd task finalize` refused because the review was recorded after a later commit.

**Deviations from spec**: none
