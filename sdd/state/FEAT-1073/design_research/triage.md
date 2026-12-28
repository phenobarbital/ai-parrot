## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: completed · Transcript: `sdd/state/FEAT-1073/design_research/`

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|
| S1 | Make re-signing precede closeout evidence, or make closeout rewrite-aware (architecture) | CONFIRM | `/sdd-done` creates the lint commit, test report and close commit before Step 8; re-signing first puts all of them on the signed history. Rewriting committed notes or the content-addressed store is not done (Non-Goals); the map translates worker-era SHAs | §2 Overview, M5 |
| S2 | Make deferred re-sign recovery idempotent after config-restore failure (risk) | CONFIRM | verified: `update-ref` (:225) runs before `_unset` (:229-231), which can raise; a retry would sign again | M4 |
| S3 | Resolve env detection from the primary checkout; fail closed on ambiguity (architecture) | CONFIRM | doctor may run from a worktree; detection resolves the primary through `repository_paths`, and only a complete virtualenv is exempt | §2, M1, M7 |
| S4 | Prevent later Bubblewrap binds from punching through the env mask (risk) | CONFIRM | mount order is significant (`protected_argv` binds after `--ro-bind /`); mask goes after all binds and a writable bind inside env/ is refused | M2, AC3 |
| S5 | Treat transient env links as owned resources with collision refusal (api) | CONFIRM (partly) | lstat/no-follow, recorded identity and "remove only unchanged links" adopted. Refusing collisions rejected: ai-parrot tracks a file in env/, so every run would refuse; shadowed entries are reported instead. Restoring `info/exclude` rejected: it is shared by all worktrees, so removal races another run; one deduplicated `/env` line is harmless | M1 |
| S6 | Represent requires_env counts in the structured test report (api) | CONFIRM (reduced) | parsing a summary sentence is fragile; the plugin writes a JSON line to a file `with-env` names and summarizes. `RunReport`/test_scope are left unchanged (`test_command` runs bypass them) | M1, M3 |
| S7 | Fail closed when the requires_env plugin is unavailable (risk) | CONFIRM | `-p parrot.sdd.pytest_requires_env` in the worker's `PYTEST_ADDOPTS` makes pytest refuse to start without it; `-p` accumulates, unlike `-m` | §2, M2 |
| S8 | Centralize host test execution in one cleanup-owning command (architecture) | CONFIRM | `with-env` owns link, cleanup, process-group wait and the summary line; both test paths and all twins call it | M1, M5 |
| S9 | Add end-to-end safety tests for the combined lifecycle (testing) | CONFIRM | matrix folded into §4 (bwrap masking with real bwrap, pytester for the plugin and `with-env`); native read denial stays a settings-shape test (a live Claude session is out of CI) | §4 |

Summary: **9** confirmed · **0** rejected · **0** escalated (S5, S6 partly adopted, reasons above).

---
