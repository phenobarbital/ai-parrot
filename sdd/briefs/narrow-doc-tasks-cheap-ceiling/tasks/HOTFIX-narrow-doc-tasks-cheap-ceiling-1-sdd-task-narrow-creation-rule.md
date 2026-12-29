# HOTFIX-narrow-doc-tasks-cheap-ceiling-1 — Narrow creation tasks rule in /sdd-task

**Brief**: `sdd/briefs/narrow-doc-tasks-cheap-ceiling.brief.md`
**Status**: pending
**Depends-on**: none
**Estimated effort**: S

## Scope and implementation steps

0. Host-applied (already committed on this branch, do not edit): `.claude/commands/sdd-task.md` is a host-protected
   file, so steps 1 and 2 were applied to it from the host. Verify with
   `grep -c "Narrow creation tasks (cheap routing)" .claude/commands/sdd-task.md` (expect 1) and copy its exact wording.
1. In `.agent/workflows/sdd-task.md`, section "3. Plan Task Decomposition", insert
   this paragraph immediately BEFORE the paragraph that starts `**Documentation task (FEAT-801).**`:

   ```markdown
   **Narrow creation tasks (cheap routing).** Work that only creates documentation, wiki pages, templates,
   fixtures or new directories is its own task, and it stays narrow so the engine can route it to a cheap seat.
   Keep its Complexity Contract score at one point or less under the default policy: `CREATE + 2×MODIFY` of at
   most 3 across at most two parent directories, or of at most 7 inside one directory, and at most four
   acceptance criteria. A third parent directory scores two points and forces a plain seat: split by directory
   instead. Never add code or test edits to such a task, and never attach a new page to a code task because it
   is small. An edit to an existing doc line that a code task makes true (a command table row, a README flag)
   stays with that code task.
   ```

2. In the same file, in the `**Documentation task (FEAT-801).**` paragraph, replace the final sentence
   `\`none\`/absent: no task.` with:

   ```markdown
   Its targets are only the listed `wiki/` pages and the wiki index: it is a narrow creation task (above), so
   every other file goes to the task that owns it; when the pages span more than two directories, emit one
   documentation task per group of at most two. `none`/absent: no task.
   ```

3. In `.agents/skills/sdd-task/SKILL.md`, step "5. Plan task decomposition", add the same two rules as list items in
   that file's compact style: one item "Narrow creation tasks (cheap routing): ..." before the
   "Documentation task (FEAT-801)" item, and the targets sentence appended to that item before
   "`none`/absent policy: no task". Keep the numbers identical to step 1.
4. In `tests/sdd_scripts/test_techwiki_closeout_contract.py`, in the test whose docstring is
   "All three sdd-task twins carry the documentation-task rule.", add inside the existing loop:
   `assert "narrow creation task" in text.lower(), twin`.
5. Regenerate the packaged copies: `python scripts/sdd/check_asset_sync.py --write`, then
   `python scripts/sdd/check_asset_sync.py --check` must exit 0. Before `--write`, run `--check` and confirm the only
   divergences are the three `sdd-task` twins; if anything else diverges, stop and report it.

Do not reword any other part of the three files. Keep the phrases "documentation task" and
"parrot sdd techwiki check" in every twin.

## Files to Create / Modify

| File | Action |
|---|---|
| `.agent/workflows/sdd-task.md` | MODIFY |
| `.agents/skills/sdd-task/SKILL.md` | MODIFY |
| `tests/sdd_scripts/test_techwiki_closeout_contract.py` | MODIFY |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md` | MODIFY |
| `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md` | MODIFY |
| `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md` | MODIFY |
| `packages/ai-parrot/src/parrot/sdd/_assets/manifest.json` | MODIFY |

## Codebase Contract

- `.claude/commands/sdd-task.md:132` and `.agent/workflows/sdd-task.md:128` — `**Documentation task (FEAT-801).** When the spec's \`docs.policy\` is \`required\`, emit exactly one`
- `.agents/skills/sdd-task/SKILL.md:76` — `   - Documentation task (FEAT-801): when the spec's ...`
- `tests/sdd_scripts/test_techwiki_closeout_contract.py:42` — `assert "documentation task" in text.lower(), twin`
- `scripts/sdd/check_asset_sync.py` — modes `--write` and `--check`; it maps `.claude/commands/sdd-*.md` and the other
  two twins into `packages/ai-parrot/src/parrot/sdd/_assets/` and rewrites `manifest.json`.
- Does NOT exist: any "narrow creation task" wording in the three twins.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": ".agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": ".agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "tests/sdd_scripts/test_techwiki_closeout_contract.py",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-task.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/manifest.json",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Acceptance criteria and test specification

- [ ] All three twins contain the narrow-creation-task rule with the same numbers (3 / two directories / 7 / four).
- [ ] The documentation-task rule in all three twins limits its targets to wiki pages and the wiki index.
- [ ] `python scripts/sdd/check_asset_sync.py --check` exits 0.
- [ ] No file outside the table changes.

## Validation Commands

- `pytest tests/sdd_scripts/test_techwiki_closeout_contract.py -q`
- `pytest tests/sdd_scripts/test_check_asset_sync.py -q`

## Completion Note

Implemented by the sdd-worker itself, on the owner's explicit authorization, after the codex seat could not write
`.agents/` and no other seat could take the task (`issue:db4f2d2be956`). The rule and the documentation-task target
limit are in all three twins, pinned in the contract test. `check_asset_sync.py --check` exits 0; `manifest.json`
regenerated byte-identical, so it has no diff. 39 tests passed (contract + asset sync); lint pass clean.

Reuse Assessment | /sdd-task authoring rule | 937590809c | three twins, packaged copies, one contract test
Decision | R6 edit at existing sites | grep "narrow creation" in .agent/.agents: no prior wording | complete fit
Close | omitted: none | unverified: effect on future /sdd-task decompositions | residual risk: none identified
