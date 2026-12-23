---
id: FEAT-1086
title: 'sdd-coder: accept literal [param] route paths'
slug: sdd-coder-literal-route-paths
type: feature
mode: investigation
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-23
  summary_oneline: 'sdd-coder: accept literal [param] route paths; evidence for FEAT-805 worktree setup'
overall_confidence: high
base_branch: dev
projects: [dev-loop, sdd-tooling]
tags: [sdd-coder, sveltekit, non-python, task-contract, pathspec]
research_state: sdd/state/FEAT-1086/
created: 2026-12-23
updated: 2026-12-23
---

# FEAT-1086 — sdd-coder: accept literal `[param]` route paths

> **Mode**: investigation
> **Confidence**: high
> **Source**: inline
> **Audit**: [`sdd/state/FEAT-1086/`](../state/FEAT-1086/)

## 0. Origin

The first full `sdd-worker` run on a SvelteKit repository with ai-parrot 3.1.3 closed its 11 tasks, but the engine dispatched only 7.
Two problems came up. The first needs a change; the second is already designed in FEAT-805 and this document only adds evidence.

## 1. Synthesis Summary

SvelteKit and Next.js name route folders with brackets (`src/routes/[tenant]/+page.svelte`). The task contract treats any bracket as a glob, so a task that
declares such a file cannot be dispatched, and neither can the tasks that depend on it. In the observed repository 336 of the 474 tracked files under
`src/routes` have a bracket in their path. The fix is to read `[` and `]` as literal characters in the two validators and in the recovery path, **and** to make
the engine's git calls use literal pathspecs; without that last part, a correct delivery could be rejected.

## 2. Codebase Findings

Paths are under `packages/ai-parrot/src/parrot/flows/dev_loop/`, at `dev` 9acb9c380c.

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `sdd_coder/engine.py` | `_CONTRACT_GLOB_CHARS`, `_contract_problems` | 259, 291 | rejects the task (`invalid_task_contract`) | F001 |
| 2 | `sdd_coder/complexity.py` | `_normalize_path` | 62 | rejects it again (`complexity_contract_invalid`) | F001 |
| 3 | `sdd_coder/engine.py` | `_git` and its callers | 357, 387, 4966, 4968, 4987 | declared paths reach git as patterns | F002 |
| 4 | `sdd_coder/recovery.py` | `_unsafe_reason` | 1440 (used at 1385, 1662) | a held attempt on such a file cannot be reused | F001 |
| 5 | `worktree_manager.py` | `SubWorktreeManager.create` | 146-175 | no dependency setup | F003 |

**Constraints**

- `[...rest]` has a second obstacle: `_normalize_path` tests `".." in path` as a substring. *Evidence*: F001
- `test_complexity.py:67` pins the rejection of `packages/file[0-9].py`; that assertion has to change. *Evidence*: F001
- `recovery.py` and `lint.py` already use literal pathspecs, so the pattern exists. *Evidence*: F002
- `_normalize_path` turns `\` into `/` after its `..` check, so a per-segment check has to run after that conversion. *Evidence*: F001

## 3. Hypothesis

### Problem 1 — brackets are literal, not a glob · Confidence: high

Reproduced with the real functions:

```bash
<python with ai-parrot 3.1.3> -I sdd/state/FEAT-1086/repro/bracket_paths.py
```

| Declared path | Engine | Complexity | Recovery |
|---|---|---|---|
| `src/routes/(app)/[tenant]/admin/+page.svelte` | rejected | rejected | rejected |
| `src/routes/[[lang]]/+page.ts` | rejected | rejected | rejected |
| `src/routes/[...rest]/+page.ts` | rejected | rejected | rejected |
| `src/routes/(app)/admin/+page.svelte` | ok | ok | ok |
| `src/*.ts` | rejected | rejected | rejected |

**Proposed change**

1. Both validators accept `[` and `]`. `*`, `?`, `{` and `}` stay rejected where they are today.
2. `_normalize_path` checks `..` per path segment, after the separators are normalised.
3. The engine's git calls that take declared paths use `GIT_LITERAL_PATHSPECS=1`, as `recovery.py` does.
4. `_unsafe_reason` in `recovery.py` accepts `[` and `]`; `*`, `?` and `\` stay refused.

No new existence check is needed: the complexity collectors already refuse a `MODIFY` target that does not exist, so `file[0-9].py` written as a glob
still fails there. The one accepted case that changes is `CREATE file[0-9].py`, which would now mean a file with that exact name, in any repository.

*If not built*: every task that touches a parameterised route has to be implemented by the orchestrator, outside the seats and their gate.

### Problem 2 — sub-worktrees without dependencies · Confidence: high on the cause

**No new design is proposed.** FEAT-805 already covers it: `worktree.setup`, G6 and module M4, run for each pool sub-worktree. It is a draft with no tasks on `dev`.
Evidence for its priority:

- In a pnpm repository 3.1.3 installs dependencies inside the scoped vitest invocation; nothing does it before the seat starts. *Evidence*: F003
- In the observed run two first attempts found no `vitest`, delivered untested code and failed validation. *Evidence*: F003

**Request**: consider shipping M4, with the parts of M1 and M3 it depends on, ahead of the rest of FEAT-805.

### Out of scope

- Any change for task paths without brackets, or for repositories without a declared `worktree.setup`.
- A baseline of already-red tests for vitest. Deferred: worth its own proposal if a red `dev` keeps blocking tasks.

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | Both validators and recovery reject a literal `[param]` path | F001 | high | reproduced on 3.1.3 |
| C2 | `git add` with that path can stage a sibling file | F002 | high | reproduced with git; the resulting `fidelity_violation` was read, not reproduced |
| C3 | A new sub-worktree has no `node_modules` | F003 | high | reproduced with `SubWorktreeManager` |
| C4 | The missing dependencies caused both failed validations | F003 | medium | both seats reported it; another seat did run its tests |
| C5 | These are all the places that need a change | F001, F002 | medium | found by reading; no patched engine was run. The spec should also check `sdd/stale.py:144`, `sdd/scripts/coder_fallback_gate.py:119` and `sdd/scripts/agy_permissions.py:594`, which treat brackets as patterns |

## 5. Open Questions

- [ ] **Should every bracket be literal, or only in paths that already exist?** — *Owner*: Jesus
  *Plausible answers*: a) always literal (recommended: a task may `CREATE` a new `[id]/` folder) · b) only when the path or its parent exists
- [ ] **Can M4 of FEAT-805 ship before the rest?** — *Owner*: Jesus

## 6. Recommended Next Step

**`/sdd-spec FEAT-1086`** for problem 1 only: it is small and well located. Problem 2 continues in FEAT-805.

## 7. Research Audit

| Artifact | Path |
|----------|------|
| Source | `sdd/state/FEAT-1086/source.md` |
| Findings | `sdd/state/FEAT-1086/findings/` |
| Reproductions | `sdd/state/FEAT-1086/repro/` |

The research was done in conversation, so its budget was not measured. No engine code was changed.
