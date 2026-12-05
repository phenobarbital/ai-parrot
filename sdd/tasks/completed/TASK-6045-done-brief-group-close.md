# TASK-6045: /sdd-done closes every issue of a fix-group brief with the claim actor

**Feature**: FEAT-965 — /sdd-brief and /sdd-fix build through sdd-worker + sdd-coder seats
**Spec**: `sdd/specs/sdd-brief-worker-coder.spec.md`
**Status**: done
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: TASK-6039, TASK-6041
**Assigned-to**: unassigned

---

## Context

Spec §3 Module 9 (`done-brief-group-close`), Goal G4, AC14. A delegated fix ends at `/sdd-done <KEY>`. Its Brief
Lane must evaluate the two keys for every issue the brief's tasks cite (before the merge, while the diff is
non-empty), close the passing ones only after a confirmed merge with the brief's `claim_actor`, and unclaim the
failing ones with that same actor.

**Host-applied task.** `.claude/commands/` and `.agents/skills/` cannot be written by worker seats. Implement from
a host session inside the feature worktree.

**Spec drift (recorded, not fixed here):** the spec lists `.agent/workflows/sdd-done.md` as a third twin, but that
twin has no Brief Lane at all (`grep -c '### 2b. Brief Lane (FEAT-698)'` → 0; it predates FEAT-698). Adding the
whole lane there is outside this task; it is left untouched.

---

## Scope

**Ladder**: R6 · reuses `/sdd-done` §2b (`.claude/commands/sdd-done.md:115`), the brief ledger close (`:703`) and `parrot sdd closeout resolve-issues` (`packages/ai-parrot/src/parrot/sdd/cli.py:331`) · prompt text only

- §2b: read `ledger_issues` and `claim_actor` (absent ⇒ `agent:sdd-brief`); run the dry-run two-key check; unclaim failing issues.
- Brief ledger close: once per issue in `ledger_issues` (fallback `[ledger_issue]`), with `--actor <claim_actor>`; still only after a confirmed merge; a PR-only finish prints one close command per issue.
- Codex skill: extend its brief bullet with the same rule.
- Regenerate `_assets/`; add contract assertions.

**NOT in scope**: `.agent/workflows/sdd-done.md` (drift above); the script (TASK-6041); `/sdd-fix` (TASK-6044).

---

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `.claude/commands/sdd-done.md` | MODIFY | §2b step 6 + group close paragraph |
| `.agents/skills/sdd-done/SKILL.md` | MODIFY | brief bullet |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md` | MODIFY | regenerated |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md` | MODIFY | regenerated |
| `tests/sdd_scripts/test_sdd_done_brief_contract.py` | MODIFY | group-close assertions |

---

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
# tests only read the twins as text; no new imports
```

### Existing Signatures to Use
| File | Anchor | Line | Count |
|---|---|---|---|
| `.claude/commands/sdd-done.md` | `### 2b. Brief Lane (FEAT-698)` | 115 | 1 |
| `.claude/commands/sdd-done.md` | ``5. Continue at Step 8 / 9.2 using `$BRANCH` for every push and PR head.`` | 131 | 1 |
| `.claude/commands/sdd-done.md` | ``**Brief ledger close (FEAT-698):** a brief with `ledger_issue` set closes its ledger issue`` | 703 | 1 |
| `.agents/skills/sdd-done/SKILL.md` | ``close its `ledger_issue` only after a confirmed merge.`` | 41 | 1 |

Current brief close command (`.claude/commands/sdd-done.md:707`):
`wikitoolkit ledger close <ledger_issue> --reason "fixed by <PR url>" --resolved-by commit:<merge-sha> --actor agent:sdd-brief`

`parrot sdd closeout resolve-issues` flags: `--worktree`, `--index`, `--base`, `--feature-id`, `--actor`, `--dry-run`
(`close_resolved_issues.py:249-254`); outcomes `closed` / `would-close` / `skipped` / `read-only` / `error`. After TASK-6041 it accepts a per-brief index.

Pinned by tests (`tests/sdd_scripts/test_sdd_done_brief_contract.py`):
- `### 2b. Brief Lane (FEAT-698)`, `never runs \`git checkout\``, `sdd/briefs/<slug>.index.json` in the lane, no `git checkout` line (lines 37-43).
- `wikitoolkit ledger close <ledger_issue>` and `only once the fix is confirmed merged` (lines 46-49) — keep both strings.
- Codex twin: `never merge into it`, `brief` (lines 52-57).

### Does NOT Exist
- ~~a Brief Lane in `.agent/workflows/sdd-done.md`~~ — see drift note
- ~~`claim_actor` / `ledger_issues` handling in `/sdd-done`~~ — added here
- ~~closing a brief's issues at PR time~~ — never; only after a confirmed merge

---

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": ".claude/commands/sdd-done.md", "action": "MODIFY"},
    {"path": ".agents/skills/sdd-done/SKILL.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md", "action": "MODIFY"},
    {"path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-done/SKILL.md", "action": "MODIFY"},
    {"path": "tests/sdd_scripts/test_sdd_done_brief_contract.py", "action": "MODIFY"}
  ],
  "contract_symbols": []
}
```

---

## Implementation Notes

### Key Constraints
- Run the two-key check BEFORE the merge (`--dry-run`): after the merge `origin/<base>...HEAD` is empty. The post-merge close uses the dry-run result, never a second evaluation.
- `claim_actor` absent ⇒ `agent:sdd-brief` (today's value) — older briefs keep working.
- A failed key is reported and unclaimed, never fatal to `/sdd-done`.
- Never merge into the `hotfix_base` (unchanged); a hotfix brief therefore never reaches the close.
- After editing: `python scripts/sdd/check_asset_sync.py --write`; `--check` exits 0.

---

## Implementation Blueprint

### Steps (in order)
1. Add step 6 to §2b after step 5 — *why*: the lane reads the brief frontmatter there.
2. Rewrite the brief ledger close paragraph for groups — *why*: AC14.
3. Codex bullet; asset sync; tests.

### `.claude/commands/sdd-done.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c '5. Continue at Step 8 / 9.2 using `$BRANCH` for every push and PR head.') -->
<!-- AFTER — insert below that line (131): -->
6. **Fix-group issues (FEAT-965).** Read `ledger_issues` (fallback `[ledger_issue]`) and `claim_actor` (fallback
   `agent:sdd-brief`) from the brief frontmatter. Before any push, evaluate the two keys:
   ```bash
   parrot sdd closeout resolve-issues --worktree "$WORKTREE_PATH" --index sdd/briefs/<slug>.index.json \
       --base "origin/$BASE_BRANCH" --actor "<claim_actor>" --dry-run
   ```
   Keep the `would-close` ids for the brief ledger close below. For every `skipped` id run
   `wikitoolkit ledger unclaim <id> --reason "<detail>" --actor <claim_actor>` and report it; never fail `/sdd-done`.

<!-- occurrences: 1 (verified: grep -c '**Brief ledger close (FEAT-698):**') — rewrite that paragraph and its block: -->
**Brief ledger close (FEAT-698, FEAT-965):** a brief with `ledger_issue` set closes its ledger issue — every
`would-close` id of step 6 for a fix-group brief — only once the fix is confirmed merged, with the brief's
`claim_actor`. PR-only finish: print one command per id next to the PR URL and close nothing yet:
```bash
wikitoolkit ledger close <ledger_issue> --reason "fixed by <PR url>" --resolved-by commit:<merge-sha> --actor <claim_actor>
```
(`<ledger_issue>` stands for each id.) After a confirmed `--merge` on a dev-based brief, run those commands.
```

### `.agents/skills/sdd-done/SKILL.md` (MODIFY)
```markdown
<!-- occurrences: 1 (verified: grep -c 'close its `ledger_issue` only after a confirmed merge.') — append to that bullet: -->
 For a fix-group brief (FEAT-965) evaluate `parrot sdd closeout resolve-issues --dry-run` over the per-brief index
 before pushing, unclaim the ids that fail a key, and close each passing id of `ledger_issues` after the confirmed
 merge with the brief's `claim_actor` (fallback `agent:sdd-brief`).
```

### `tests/sdd_scripts/test_sdd_done_brief_contract.py` (MODIFY)
```python
# APPEND:
def test_fix_group_brief_closes_with_claim_actor() -> None:
    """AC14: every issue of a fix-group brief closes after merge with the recorded actor; failures are unclaimed."""
    # FILL IN: assert in the Claude doc: "ledger_issues", "claim_actor", "resolve-issues", "--dry-run",
    #          "ledger unclaim", "--actor <claim_actor>"; and in _TWIN: "claim_actor", "resolve-issues"
```

### FILL IN checklist
- [ ] Keep the pinned strings (`wikitoolkit ledger close <ledger_issue>`, `only once the fix is confirmed merged`).
- [ ] New contract test.

---

## Acceptance Criteria

- [ ] `/sdd-done <KEY>` closes each issue of a fix-group brief only after a confirmed merge, with `claim_actor`; a PR-only finish prints one close command per issue; an issue failing a key is unclaimed with that actor (spec AC14).
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0.

---

## Validation Commands

- `pytest tests/sdd_scripts/test_sdd_done_brief_contract.py -q`
- `pytest tests/sdd/test_ledger_workflow_twins.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

---

## Test Specification

See the blueprint test block.

---

## Agent Instructions

1. **Host session only**, inside the feature worktree; never on `dev`.
2. Confirm TASK-6039 and TASK-6041 are `done`.
3. Mark `in-progress`, edit, run `check_asset_sync.py --write`, run the Validation Commands, commit only the listed files, close with `parrot sdd task close TASK-6045 sdd-brief-worker-coder verified`, fill in the Completion Note (mention the `.agent/workflows/sdd-done.md` drift).

---

## Completion Note

Done from a host session (2026-12-05), commit 6e61682768.

- §2b step 6: reads `ledger_issues` (fallback `[ledger_issue]`) and `claim_actor` (fallback `agent:sdd-brief`), runs `parrot sdd closeout resolve-issues … --dry-run` before any push, keeps the `would-close` ids and unclaims the `skipped` ones with the claim actor.
- Brief ledger close: one `wikitoolkit ledger close … --actor <claim_actor>` per id, only after a confirmed merge; a PR-only finish prints the commands.
- Codex skill bullet extended with the same rule.
- Drift left as recorded: `.agent/workflows/sdd-done.md` has no Brief Lane and was not touched.
- Validation: 65 passed across the three listed test files, plus the seven other test files that read `sdd-done.md`; `check_asset_sync.py --check` exits 0.
