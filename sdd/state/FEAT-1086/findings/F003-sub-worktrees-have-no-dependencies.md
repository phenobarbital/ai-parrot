# F003 — A sub-worktree has no `node_modules` until the gate runs

- `worktree_manager.py:146` `SubWorktreeManager.create` runs `git worktree add` and `_sync_native_artifacts` (`:175`), nothing else.
  `repro/pool_worktree.py`: the feature worktree has vitest, the new sub-worktree has no `node_modules`.
- `test_scope/runners/vitest.py:23` installs offline from the pnpm store when `pnpm-lock.yaml` exists, but only inside the vitest
  invocation that the scoped test runner builds. Nothing runs it before the seat starts.
- In the observed run, the first attempts of two tasks reported `bwrap: execvp vitest: No such file or directory` and then failed validation.
  Another seat did run its tests in a first attempt; how it got the dependencies was not established.
- FEAT-805 (`sdd/specs/sdd-non-python-repos.spec.md`, draft, no task index on `dev`) already specifies the fix: `worktree.setup` in `sdd/config.json`
  (G6, module M4), run by `ensure_worktree` and by the sdd-coder pool for each sub-worktree. `parrot/sdd/config.py` has no such block on `dev`.
