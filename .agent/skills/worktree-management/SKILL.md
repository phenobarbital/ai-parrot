---
name: worktree-management
description: Single source of truth for git worktrees in this repo — where they live, how they are created, how to work inside one, how to finish and clean up. Replaces using-git-worktrees, worktree-start-feature, worktree-status and worktree-pr-and-clean.
---

# Worktree Management

Worktrees isolate **features** from each other: one worktree per feature (or
hotfix); the tasks of a feature run sequentially inside that same worktree.
Branch *policy* (which base each flow type uses, sync-down, `/sdd-done` never
targeting the hotfix base) lives in `sdd/WORKFLOW.md` § Git Configuration — this file is the
how-to.

## 1. Where they live, how they are named

- Always under the worktree root (default `.parrot/worktrees/`, override with an exported `WORKTREE_BASE_PATH`).
- Names come from `parrot.sdd.scripts.sdd_meta.plan_worktree`, never invented:
  - feature → `feat-<FEAT-ID>-<slug>` (the doubled `feat-FEAT-` prefix is intentional — `/sdd-done` greps on it)
  - hotfix → `hotfix-<JIRA-KEY>-<slug>`
- Base ref is **always `origin/<base_branch>`** — `dev` (or `staging` during a freeze) for features, `main` for hotfixes — never `HEAD`, so a worktree can never inherit an unpushed local commit (FEAT-466).

## 2. Create (idempotent)

```bash
if [ -f .venv/bin/activate ]; then source .venv/bin/activate; fi   # only a repo with a project venv
parrot sdd worktree ensure --slug <slug> --feature-id FEAT-<NNN>   # feature → origin/<base_branch>
parrot sdd worktree ensure --slug <slug> --jira-key <JIRA-KEY>     # hotfix  → origin/<hotfix_base>
```

- Created by whoever implements: `/sdd-start`, `sdd-worker`, `/sdd-fix` (Fast lane, via `--brief-key <ledger-short-id> --base-branch dev`), and the dev-loop orchestrators (`sdd-planner`, `sdd-research`, `sdd-autopilot`). `/sdd-task` creates none (FEAT-552).
- **Never** `claude --worktree` (it branches from `main`, which has no SDD artifacts) and never hand-build `git worktree add` for SDD work.
- Skip the worktree entirely for docs-only changes, single-commit fixes, single-task specs and brainstorms — work on a plain branch.

## 3. Inspect

```bash
git worktree list                         # primary checkout + every worktree
git -C <path> rev-parse --abbrev-ref HEAD  # branch
git -C <path> status --porcelain           # empty = clean
```

The active worktree is the one whose branch matches the feature at hand; with
several candidates prefer the newest `feat-*` / `hotfix-*` entry. Report
**path, branch, clean / not clean**, and remind: *all feature edits happen
inside `<path>`* — never in the primary checkout.

## 4. Work inside

- Run git as `git -C <path> ...` (or `cd` in). Use small commits, one task per commit. From a trusted host shell, **push early** (`git push origin <branch>`): other sessions may merge or `reset --hard` the shared tree, and only pushed commits are safe. The interactive launcher, `parrot devloop launch-worker FEAT-<NNN>`, creates/reuses the worktree and sets its upstream on the host. Never push from a worker sandbox.
- The shared `.venv` is editable-installed against the **main checkout**, so a bare `pytest` inside a worktree imports the wrong branch. Prefix with `PYTHONPATH=packages/ai-parrot/src` (one entry per changed package). Never `uv sync` inside a worktree — it repoints the shared venv's `.pth` and breaks `import parrot` for every session once the worktree is removed.
- Compiled artifacts arrive with the worktree (FEAT-722): every `.so` is gitignored, so `ensure_worktree` copies the ones declared in the root `pyproject.toml` (`[tool.parrot.worktree]`) from the main checkout on create **and** on reuse, and the `sdd-coder` pool does the same for each attempt sub-worktree. A missing artifact is built automatically in the main checkout, under a per-group lock. Do NOT hand-copy `.so` files and never run `maturin develop` to repair a tree — it rewrites the shared `.venv`. If a warning says a build was refused or failed, run it yourself: `cd packages/ai-parrot && python setup.py build_ext --inplace` or `make -C packages/navrules build-rust-wheel`. Opt out with `--no-native-sync` / `--no-autobuild`, or `PARROT_WORKTREE_SYNC_NATIVE=0` / `PARROT_WORKTREE_AUTOBUILD=0`.
- Linked workers can write to the primary checkout's validated `.parrot/research/` only for shared research.
  A symlink or non-directory at either component blocks the grant. Never widen it to `.parrot/`.
  Disposable scratch stays under `artifacts/private/<run-id>/` in the current checkout.
  Primary artifact permissions stay unchanged. Both private locations must remain ignored and untracked.
- Sandboxed sessions never load the `user` setting source: a `PreToolUse` hook in `~/.claude` that rewrites Bash input (RTK's global hook included) can replace the Bubblewrap wrapper (`issue:6756c929a450`). Launch a worker with `parrot sdd launch worker <FEAT-ID|KEY>` (features and briefs; add `--tmux [--detach]` to run it unattended). With `PARROT_SDD_SANDBOX_BACKEND` unset the hook runs each command natively when Claude Code's native sandbox is active and through Bubblewrap otherwise; `PARROT_SDD_SANDBOX_BACKEND=bubblewrap` forces the legacy wrapper.
- Run the tests your task names; do not start with a full baseline sweep.
- Need a tree of the base ref (e.g. to check a failure is pre-existing)? `parrot sdd worktree baseline create --base origin/<base_branch>` — never `git archive` / a hand-built `git worktree add --detach`: those carry no gitignored `.so` files. Remove it with `parrot sdd worktree baseline remove <path>`.
- Need a base fix inside the sandbox? Run `parrot sdd worktree sync-base <FEAT-ID|KEY|name|path> --cherry-pick <sha>`. Never run `git fetch`, `git pull` or `git push` inside the worker sandbox. Full-base sync is a host operator action before starting the worker. If push-protection prerequisites are missing, ask the host operator to provision them; never change protected Git config. The host entry point prints the stale-base advisory; do not run that check inside the sandbox.

### Where a push may run

A push runs only on the host. Inside a worker sandbox it never runs: the sandbox has no route to `github.com`, and a worktree a worker used carries the FEAT-813 guard (`remote.origin.pushurl=no_push` in its own `config.worktree`).

| Where | Push? | What to do |
|---|---|---|
| Worker sandbox (`sdd-worker`, `sdd-coder` seats) | Never | Commit only; the host pushes. `wikitoolkit ledger outbox integrate` refuses with `sandbox-host-only` and keeps the batch sealed. |
| Host, primary checkout | Yes | The guard is never set there; `push-protection` refuses to touch it. |
| Host, a worktree no worker used | Yes | No guard. |
| Host, a worktree a worker used | Only after `parrot sdd worktree push-protection disable <worktree>` | `/sdd-done` Step 8 does this; `push-protection status <worktree>` shows whether the guard is still on. |
| A new worktree created *from* a guarded worktree | Inherits the guard | `git worktree add` copies the calling worktree's `config.worktree`. That is intended for coder sub-worktrees; a host tool that pushes creates its checkout from the primary checkout, as the ledger integrator does (issue:f35f51d21b25). |

Never clear the guard with `git remote set-url --push` or `git config remote.origin.pushurl`: from a worktree they write the shared `.git/config` and block every checkout (issue:d0c89274743b).

## 5. Finish

- Working tree clean, branch pushed.
- SDD lane: `/sdd-done <FEAT-ID>` verifies the tasks, stamps the index, pushes, opens a PR feature → `base_branch` (`main` included for a hotfix brief; `--merge` merges directly, but it never merges into `main`) and cleans up.
- Ad-hoc lane: `gh pr create --base <base_branch> --head <branch> --title "..." --body "..."` — never against `main` for a feature. If `gh` is missing or unauthenticated, hand the user the exact commands instead.
- Changing an open PR (base, title, body): never `gh pr edit` — on repositories that still carry "Projects (classic)" data it fails with a GraphQL `Projects (classic)` deprecation error, a `gh` CLI bug and not an SDD-flow problem. Go straight to the REST API: `gh api -X PATCH "repos/{owner}/{repo}/pulls/<number>" -f base=<base_branch>` (`-f title=...` / `-f body=...` for the other fields; `gh` fills in `{owner}/{repo}` itself). Do not try `gh pr edit` first and do not retry it.

## 6. Clean up

```bash
/remove-worktree                          # list first; refuses worktrees with a live sdd-worker
git worktree remove "$WORKTREES_DIR/<name>"
git worktree prune                        # drop stale admin data
```

Never remove a worktree with uncommitted changes, never `--force` unless the
user explicitly asks, and look for orphan directories under
the worktree root that `git worktree list` no longer knows about —
`/remove-worktree` handles those; `prune` does not.

If you still have worktrees under the legacy location, run the migration recipe
`parrot self doctor` prints (it moves them to the new worktree root and ends with
`git worktree repair`) and update your workflows.

Untracked leftovers (logs or scratch files a tool left behind) are not uncommitted
changes, but `git worktree remove` refuses them too unless the path is gitignored. Park
them aside first — `/sdd-done` moves them to `${SDD_HOOKS_ARTIFACT_ROOT:-/tmp/claude-$(id -u)/sdd-hooks}/<FEAT-ID>/worktree-leftovers/` —
instead of forcing (issue:4a534ef4f3ee).
