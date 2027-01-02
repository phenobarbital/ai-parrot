# TASK-7028: Workflow twins unbound-claim guidance

**Feature**: FEAT-1111 — Unbound Claim Conflict Reporting
**Spec**: `sdd/specs/scripts-issue-claims-fixes-2.spec.md`
**Status**: done
**Priority**: medium
**Estimated effort**: S (< 2h)
**Depends-on**: TASK-7027
**Assigned-to**: unassigned
**Discovered-from**: `issue:67c78430847b`

---

## Context

Spec §3 Module 2. After TASK-7027, `parrot sdd closeout resolve-issues --action claim` exits `3` with
`"status": "claimed_unbound"` and `"revision"` when the ledger claim succeeded but persisting the first binding
failed. The `/sdd-fix` and `/sdd-brief` workflow documents must tell agents and operators that this outcome means the
issue may remain claimed and unbound in the ledger (report its `revision` and do not assume it stayed open), while
preserving `"a non-zero exit DROPS that issue and continues"` and exact twin parity (`issue:67c78430847b`).

**Host-applied files.** `.claude/commands/sdd-fix.md` and `.claude/commands/sdd-brief.md` are write-protected in the
worker sandbox, so they are omitted from the target table below. Edit their packaged copies under
`packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/`; the host copies those two files over
`.claude/commands/` during host closeout (exact pattern of FEAT-1101 `TASK-6934`). Until the host copies them, only
the parity assertions comparing `.claude/commands/` with `_assets/` fail — list those two files in the Completion
Note, close this task as `partial`, and do not bypass the sandbox protection.

---

## Scope

**Ladder**: R6 · reuses `sdd-fix` claim step (`.claude/commands/sdd-fix.md:73`), `sdd-brief` claim step (`.claude/commands/sdd-brief.md:92`) · est. 18 LOC

- Update the `sdd-fix` step 3 claim text across `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md`, and
  the three packaged copies under `packages/ai-parrot/src/parrot/sdd/_assets/` to state that exit `3` with
  `status: "claimed_unbound"` means the issue may remain claimed and unbound at the returned `revision` (report it for
  operator recovery rather than assuming it stayed open), keeping the exact phrase
  `"a non-zero exit DROPS that issue and continues"`.
- Update the `sdd-brief` step 4 claim text across `.agent/workflows/sdd-brief.md`, `.agents/skills/sdd-brief/SKILL.md`,
  and the three packaged copies under `packages/ai-parrot/src/parrot/sdd/_assets/` with the matching `claimed_unbound`
  guidance.
- Add `"claimed_unbound"` to `LANE_TOKENS["fix"]` and `LANE_TOKENS["brief"]` in
  `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py`.

**NOT in scope**: Python coordinator code (`issue_claims.py`, `close_resolved_issues.py`), `sdd-done` files, or wiki pages.

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` | MODIFY | Packaged Claude `sdd-fix` command |
| `.agent/workflows/sdd-fix.md` | MODIFY | Antigravity `sdd-fix` workflow |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md` | MODIFY | Packaged Antigravity `sdd-fix` copy |
| `.agents/skills/sdd-fix/SKILL.md` | MODIFY | Codex `sdd-fix` skill |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md` | MODIFY | Packaged Codex `sdd-fix` copy |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` | MODIFY | Packaged Claude `sdd-brief` command |
| `.agent/workflows/sdd-brief.md` | MODIFY | Antigravity `sdd-brief` workflow |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md` | MODIFY | Packaged Antigravity `sdd-brief` copy |
| `.agents/skills/sdd-brief/SKILL.md` | MODIFY | Codex `sdd-brief` skill |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md` | MODIFY | Packaged Codex `sdd-brief` copy |
| `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` | MODIFY | Add `"claimed_unbound"` token assertions for `fix` and `brief` lanes |

---

## Codebase Contract (Anti-Hallucination)

Verified at `70d3118ea4`. Re-check every anchor before editing.

### Verified Imports
```python
# No new Python imports beyond those already in packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py
LANE_TOKENS: dict[str, tuple[str, ...]]  # line 32
```

### Does NOT Exist
- No automatic unclaim or `--reviewed-orphan` command in any workflow twin (`UNSAFE` regexes in `test_issue_closure_workflows.py` forbid them)
- No change to `"a non-zero exit DROPS that issue and continues"` (pinned by `packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py:41`)

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-fix.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-fix/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": ".agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-brief.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-brief/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py#LANE_TOKENS"
  ]
}
```

---

## Implementation Notes

- Keep the normalized body of all three `sdd-fix` twins identical (`TestFixTwins.test_complete_procedure_is_identical_across_hosts`).
- Keep every twin byte-for-byte identical to its packaged copy under `packages/ai-parrot/src/parrot/sdd/_assets/`.
- Do NOT introduce any `--action <unknown>` flag or any pattern matching `UNSAFE` (`wikitoolkit ledger unclaim`,
  `--action release-claim ... --reviewed-orphan`).

---

## Implementation Blueprint

### Steps (in order)
1. Read TASK-7027's merged `_claim_action` report shape — *why*: ensures exact field names (`claimed_unbound`, `revision`, exit `3`).
2. Update all 5 `sdd-fix` files (packaged Claude + Antigravity + packaged Antigravity + Codex + packaged Codex) identically around step 3's claim sentence — *why*: keeps normalized twin parity and preserves `test_fix_group_selection_docs.py:41`.
3. Update all 5 `sdd-brief` files (packaged Claude + Antigravity + packaged Antigravity + Codex + packaged Codex) around step 4's claim sentence — *why*: keeps both claiming workflows consistent.
4. Add `"claimed_unbound"` to `LANE_TOKENS["fix"]` and `LANE_TOKENS["brief"]` in `test_issue_closure_workflows.py` — *why*: prevents regressions across all twins.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md` (MODIFY)
*(Apply the identical prose edit to `.agent/workflows/sdd-fix.md`, `.agents/skills/sdd-fix/SKILL.md`, and their `_assets/` copies.)*
```markdown
# occurrences: 1 (verified: grep -Fc 'The claim is authoritative: a non-zero exit DROPS that issue and continues.' packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-fix.md)
# AT `   The claim is authoritative: a non-zero exit DROPS that issue and continues.` (verified: sdd-fix.md:73)
   The claim is authoritative: a non-zero exit DROPS that issue and continues.
   <!-- FILL IN: clarify that exit 3 with `status: "claimed_unbound"` means the issue may remain claimed and unbound
        in the ledger at the returned `revision` (report it for operator recovery via `audit-claims` rather than
        assuming it stayed open) — bounded by AC4 -->
```
**Why this shape**: Keeps the pinned `"a non-zero exit DROPS that issue and continues"` substring verbatim while
making the `claimed_unbound` / `revision` warning explicit across all three `sdd-fix` twins.

### `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md` (MODIFY)
*(Apply the identical prose edit to `.agent/workflows/sdd-brief.md` and its `_assets/` copy; apply the compact summary equivalent to `.agents/skills/sdd-brief/SKILL.md` and its `_assets/` copy at line 63 `4. **Claim a ledger source**`.)*
```markdown
# occurrences: 1 (verified: grep -Fc 'The binding file must not exist yet. The action claims only an open issue, and a non-zero exit means this session' packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-brief.md)
# AT `The binding file must not exist yet. The action claims only an open issue, and a non-zero exit means this session` (verified: sdd-brief.md:92)
<!-- FILL IN: state that exit 3 with `status: "claimed_unbound"` means the issue may remain claimed and unbound at
     the returned `revision` and must be reported for operator recovery rather than assumed open — bounded by AC4 -->
```
**Why this shape**: Aligns `sdd-brief` step 4 with `sdd-fix` step 3 so neither workflow drops a `claimed_unbound`
failure silently.

### `packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py` (MODIFY)
```python
# occurrences: 1 (verified: grep -Fc 'LANE_TOKENS: dict[str, tuple[str, ...]] = {' packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py)
# INSIDE `LANE_TOKENS` (verified: packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py:32)
# FILL IN: add `"claimed_unbound"` to both `LANE_TOKENS["fix"]` and `LANE_TOKENS["brief"]` — bounded by AC4
```
**Why this shape**: Pins the `claimed_unbound` contract in the existing parity suite.

### FILL IN checklist
- [ ] `sdd-fix` twins (5 files) — add `claimed_unbound` / `revision` guidance keeping exact parity; bounded by AC4
- [ ] `sdd-brief` twins (5 files) — add `claimed_unbound` / `revision` guidance matching packaged copies; bounded by AC4
- [ ] `test_issue_closure_workflows.py::LANE_TOKENS` — add `"claimed_unbound"` to `fix` and `brief`; bounded by AC4

---

## Acceptance Criteria

Covers: AC4

- [ ] All 5 `sdd-fix` worker-writable files and all 5 `sdd-brief` worker-writable files carry the `claimed_unbound` / `revision` guidance
- [ ] `LANE_TOKENS` in `test_issue_closure_workflows.py` checks `"claimed_unbound"` for `fix` and `brief`
- [ ] Non-`.claude/commands/` contract tests pass; if `.claude/commands/` is write-protected in the sandbox, list the 2 host-applied files in Completion Note and close as `partial`

---

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_issue_closure_workflows.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py -q`
- `pytest tests/sdd/test_ledger_workflow_twins.py -q`
- `pytest tests/sdd/test_sdd_fix_docs.py -q`
- `pytest tests/sdd_scripts/test_sdd_brief_command_contract.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q`

---

## Test Specification

Run the Validation Commands above. In a worker sandbox where `.claude/commands/` is read-only, only the assertions
comparing `.claude/commands/sdd-{fix,brief}.md` to `_assets/` are expected to wait for host copy during `/sdd-done`.

---

## Agent Instructions

1. Work in the `FEAT-1111` worktree. Verify `TASK-7027` is `done` in `sdd/tasks/index/scripts-issue-claims-fixes-2.json`.
2. Edit all 11 listed files, keeping twin parity exact.
3. Run the Validation Commands with `PYTHONPATH=packages/ai-parrot/src`.
4. Commit only the listed files, then close with `parrot sdd task close TASK-7028 scripts-issue-claims-fixes-2 verified` (or `partial` if `.claude/commands/` awaits host copy).

---

## Completion Note

- Task: TASK-7028
- Feature: scripts-issue-claims-fixes-2
- Implementation SHA: 86b441598e827e79457d3fe65e6c0b4fc8cc657c
- Closed at (UTC): 2027-01-01T04:17:41+00:00
- Fix commits: none

| Metric | Value |
|---|---|
| validation_refs | 1 |
| fix_commits | 0 |
| host_deferred | packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py :: command=pytest packages/ai-parrot/tests/sdd/test_wheel_only_foreign_repo.py -q :: prerequisite=network access to pypi.org or PARROT_WHEEL_PATH |
| seat_summary | Seat: sonnet · Backend: native · Model: sonnet · Attempts: 2 · Duration: 224s · Tokens: 178825 total |
