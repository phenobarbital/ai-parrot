---
id: F005
query_id: Q014
type: grep
intent: "Installed surface that foreign repos already carry: `-m parrot.sdd...` and `parrot sdd ...` lines inside packaged assets and hooks."
executed_at: 2026-12-27T13:52:41Z
duration_ms: 1119
parent_id: null
depth: 0
lane_ids: [FC-005]
---

# F005 — parrot.sdd module names and parrot sdd CLI lines inside packaged assets

## Summary

Inside `packages/ai-parrot/src/parrot/sdd/_assets` there are zero `-m parrot.sdd` invocations. The dotted name `parrot.sdd.scripts.<module>` appears on 42 lines in 22 asset files, always as prose references in Markdown/TOML (never as an executed command); modules named: `sdd_meta` (16), `reserve_ids` (9), `worktree_status` (3), `check_e2e_closeout` (3), `check_task_graph` (3), `check_task_state` (2), `finalize_task` (2), `migrate_index` (1), `id_ledger` (1), `check_id_collisions` (1), `ensure_worktree` (1). The executable surface is the CLI spelling: `parrot sdd ` occurs 395 times across 54 asset files. The import name `parrot.sdd` and the `parrot sdd` console command are therefore what deployed foreign repos carry; neither names the distribution.

Lines per asset subtree (dotted-name hits): `agent/workflows` 9, `agents/agents` 1, `agents/skills` 13, `claude/agents` 2, `claude/commands` 9, `claude/rules` 1, `codex/agents` 1, `sdd/WORKFLOW.md` 5, `sdd/sdd_templates` 1.

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/_assets/sdd/WORKFLOW.md`
  lines: 36, 250, 313, 316, 340
  symbol: prose references
  excerpt: |
    `FEAT-<NNN>` via `parrot.sdd.scripts.reserve_ids` (not for hotfixes).
    > split into per-spec files by `parrot.sdd.scripts.migrate_index`. The original
    - **`parrot.sdd.scripts.id_ledger`** — the `IdLedger` Pydantic model plus
    - **`parrot.sdd.scripts.reserve_ids`** — the allocator `/sdd-task` and
    - **`parrot.sdd.scripts.check_id_collisions`** — an independent, read-only

- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/rules/worktree-management.md`
  lines: 16
  symbol: prose reference
  excerpt: |
    - Names come from `parrot.sdd.scripts.sdd_meta.plan_worktree`, never invented:

- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-done.md`
  lines: 259, 741, 1003
  symbol: prose references (31 `parrot sdd ` occurrences in this file)
  excerpt: |
    in `parrot.sdd.scripts.check_e2e_closeout`. Do not restate or
    > the feature branch in Step 7, and CI's `parrot.sdd.scripts.check_task_state`
    - Frontmatter parser: `parrot.sdd.scripts.sdd_meta`

- path: `packages/ai-parrot/src/parrot/sdd/_assets/agent/workflows/sdd-done.md`
  lines: 258, 740, 1002
  symbol: twin of the claude command (31 `parrot sdd ` occurrences)
  excerpt: |
    in `parrot.sdd.scripts.check_e2e_closeout`. Do not restate or

- path: `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-task/SKILL.md`
  lines: 49, 276-278
  symbol: prose references
  excerpt: |
    1. Read spec frontmatter with `parrot.sdd.scripts.sdd_meta.parse()`:
    - `parrot.sdd.scripts.sdd_meta`
    - `parrot.sdd.scripts.reserve_ids`
    - `parrot.sdd.scripts.check_task_graph`

- path: `packages/ai-parrot/src/parrot/sdd/_assets/agents/skills/sdd-start/SKILL.md`
  lines: 35, 174-175
  symbol: prose references
  excerpt: |
    - Use `parrot.sdd.scripts.finalize_task`; do not hand-copy active tasks to completed.
    - `parrot.sdd.scripts.finalize_task`
    - `parrot.sdd.scripts.ensure_worktree`

- path: `packages/ai-parrot/src/parrot/sdd/_assets/codex/agents/sdd-worker.toml`
  lines: 101
  symbol: prose reference in agent prompt
  excerpt: |
    2. Read the referenced spec and parse type/base_branch with parrot.sdd.scripts.sdd_meta.

- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md`
  lines: 286
  symbol: prose reference (18 `parrot sdd ` occurrences in this file)
  excerpt: |
    come from `parrot.sdd.scripts.sdd_meta.plan_worktree`.

- path: `packages/ai-parrot/src/parrot/sdd/_assets/claude/commands/sdd-spec.md`
  lines: 29, 169
  symbol: prose references (21 `parrot sdd ` occurrences)
  excerpt: |
      reserved via `parrot.sdd.scripts.reserve_ids` (FEAT-387) — a git-native
    `parrot.sdd.scripts.sdd_meta.resolve_flow()` — explicit `--type`/`--base-branch`

## Notes

- `-m parrot.sdd.scripts.*` command lines do exist outside `_assets`, generated at runtime: `packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:593` and `:637` write hook commands of the form `<python> -m parrot.sdd.scripts.worktree_environment --hook` into worker settings (FC-008), and `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:643, 664` spawn `-m parrot.sdd.scripts.worktree_root` / `ensure_worktree` (FC-001).
- The hook scripts under `_assets/claude/hooks/*.sh` contain no dotted-name hit; their contents (which command they exec) were not read.
- `packages/ai-parrot/src/parrot/launcher.py:400-402` hard-codes three `parrot sdd ...` hook argv fast paths (`sdd worktree guard --hook`, `sdd hooks dangerous-actions --hook`, `sdd experience hook`) that installed hooks rely on (FC-001).
- [cross-lane: type=wiki, intent=Which hook command lines 'parrot sdd install' writes into a foreign repo's .claude/settings.json and git hooks]
