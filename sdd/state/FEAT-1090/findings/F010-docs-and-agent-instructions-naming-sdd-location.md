---
id: F010
query_id: Q022
type: grep
intent: "Docs and agent instructions that state where SDD lives."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-013]
---

# F010 — Docs and agent instructions that name parrot.sdd or parrot/sdd

## Summary

22 lines in 10 files match across `CLAUDE.md`, `.agent`, `docs`, `.claude/rules`, `sdd/WORKFLOW.md` and `sdd/CONVENTIONS.md`. 19 are dotted module names (`parrot.sdd.scripts.<module>`); the other 3 are false positives on `.parrot/sdd_hooks.toml`. No file states a filesystem location (`packages/ai-parrot/src/parrot/sdd` or `parrot/sdd/`) for the package, and `docs/` and `sdd/CONVENTIONS.md` have no match. The dotted names stay valid if the import name is unchanged. Each matched instruction file has a packaged twin under `packages/ai-parrot/src/parrot/sdd/_assets` with the same lines (FC-005), kept byte-identical by the CI asset-sync check (FC-010).

Per file: `CLAUDE.md` 2, `sdd/WORKFLOW.md` 5, `.claude/rules/worktree-management.md` 1, `.agent/agents/sdd-worker/agent.md` 1, `.agent/workflows/sdd-status.md` 1, `.agent/workflows/sdd-spec.md` 2, `.agent/workflows/sdd-start.md` 1, `.agent/workflows/sdd-done.md` 6 (3 dotted + 3 false positives), `.agent/workflows/sdd-task.md` 2, `.agent/skills/worktree-management/SKILL.md` 1.

## Citations

- path: `CLAUDE.md`
  lines: 214, 288
  symbol: ID ledger and migration notes
  excerpt: |
    via `parrot.sdd.scripts.reserve_ids` (not scanned-and-incremented by hand). Its
    split per-spec by `parrot.sdd.scripts.migrate_index`. The monolith is preserved

- path: `sdd/WORKFLOW.md`
  lines: 36, 250, 313, 316, 340
  symbol: module references
  excerpt: |
    `FEAT-<NNN>` via `parrot.sdd.scripts.reserve_ids` (not for hotfixes).
    > split into per-spec files by `parrot.sdd.scripts.migrate_index`. The original
    - **`parrot.sdd.scripts.id_ledger`** — the `IdLedger` Pydantic model plus
    - **`parrot.sdd.scripts.reserve_ids`** — the allocator `/sdd-task` and
    - **`parrot.sdd.scripts.check_id_collisions`** — an independent, read-only

- path: `.claude/rules/worktree-management.md`
  lines: 16
  symbol: naming rule
  excerpt: |
    - Names come from `parrot.sdd.scripts.sdd_meta.plan_worktree`, never invented:

- path: `.agent/skills/worktree-management/SKILL.md`
  lines: 17
  symbol: twin of the rule
  excerpt: |
    - Names come from `parrot.sdd.scripts.sdd_meta.plan_worktree`, never invented:

- path: `.agent/agents/sdd-worker/agent.md`
  lines: 224
  symbol: module reference
  excerpt: |
    come from `parrot.sdd.scripts.sdd_meta.plan_worktree`.

- path: `.agent/workflows/sdd-done.md`
  lines: 258, 325, 348, 740, 773, 1002
  symbol: module references (258, 740, 1002) and `.parrot/sdd_hooks.toml` false positives (325, 348, 773)
  excerpt: |
    in `parrot.sdd.scripts.check_e2e_closeout`. Do not restate or
    Repository-defined hooks from `.parrot/sdd_hooks.toml` (absent file ⇒ only the built-in `secret-leaks` check). The dispatcher is
    > the feature branch in Step 7, and CI's `parrot.sdd.scripts.check_task_state`
    - Frontmatter parser: `parrot.sdd.scripts.sdd_meta`

- path: `.agent/workflows/sdd-spec.md`
  lines: 33, 173
  symbol: module references
  excerpt: |
      reserved via `parrot.sdd.scripts.reserve_ids` (FEAT-387) — a git-native
    `parrot.sdd.scripts.sdd_meta.resolve_flow()` — explicit `--type`/`--base-branch`

- path: `.agent/workflows/sdd-task.md`
  lines: 31-32
  symbol: module references
  excerpt: |
      `parrot.sdd.scripts.check_task_graph` on the index before committing (§4b).
    - **`TASK-<NNN>` numbers are reserved via `parrot.sdd.scripts.reserve_ids`

- path: `.agent/workflows/sdd-start.md`
  lines: 307
  symbol: module reference
  excerpt: |
    - Frontmatter parser: `parrot.sdd.scripts.sdd_meta`

- path: `.agent/workflows/sdd-status.md`
  lines: 210
  symbol: module reference
  excerpt: |
    - Worktree reconciliation: `parrot.sdd.scripts.worktree_status` (`--reconcile`)

## Notes

- The query's path list does not include `.claude/commands`, `.claude/agents`, `.claude/skills`, `.agents/` or `.codex/`; their packaged copies do carry the same dotted names (FC-005), so the sources presumably do too — not searched here.
- `CLAUDE.md` and `.agent/CONTEXT.md` describe the workspace package matrix (per the loaded project instructions) without an SDD row; this pattern would not match such a table, so a statement like "SDD ships in ai-parrot" in prose form was not searched for.
- The pattern cannot find docs that say "ai-parrot" where they mean "the distribution that ships SDD" (for example `installer.py:224` "broken ai-parrot install", FC-007).
- [cross-lane: type=wiki, intent=wiki/sdd-tooling pages that state the SDD package location or distribution name]
