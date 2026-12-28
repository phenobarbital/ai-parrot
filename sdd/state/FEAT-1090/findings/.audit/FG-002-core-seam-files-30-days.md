---
id: FG-002
query_id: Q071
type: git_log
intent: "Recent activity in the core files the seams touch (conflict risk)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 946
parent_id: null
depth: 0
---

# FG-002 — 30-day activity in the four core seam files

## Summary

In the last 30 days (2026-12-01 to 2026-12-23) the four files received 23 non-merge commits plus one PR merge: `feature_launcher.py` 11, `doctor.py` 6, ledger `integration.py` 5, `launcher.py` 1. Authors: Jesus Lara 16, Juan2coder 5 (all on `feature_launcher.py`, 2026-12-01), Arturo Martinez 2 (`doctor.py`, 2026-12-17). The most recent change to any of them is 2026-12-23 (`integration.py`, four commits that day from the sdd-jira-auto-create feature and its follow-ups).

## Citations

- 4e7c196ee0 | 2026-12-23 | Jesus Lara | fix(sdd): add `parrot sdd jira` and drop bare python from the shipped SDD docs | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- 53c9c4a079 | 2026-12-23 | Jesus Lara | style: apply diff-scoped SDD lint | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- 13b33bed93 | 2026-12-23 | Jesus Lara | fix(sdd-jira-auto-create): close the five review findings | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- 3559367df1 | 2026-12-23 | Jesus Lara | feat(sdd-jira-auto-create): TASK-6770 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- 1a38d2cb80 | 2026-12-08 | Jesus Lara | fix(ledger): host delivery never inherits the sandbox push guard (issue:f35f51d21b25) | `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/integration.py`
- d1f371d571 | 2026-12-21 | Jesus Lara | fix(sdd-launch): tolerate sandbox config.lock stubs when setting the upstream | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- ea5b805811 | 2026-12-20 | Jesus Lara | feat(dev-loop-feature-launcher-fixes-2): TASK-6687 — Defer commit signing in the worker worktree at launch | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 14ea8ca7a4 | 2026-12-20 | Jesus Lara | feat(dev-loop-feature-launcher-fixes-2): TASK-6686 — tmux env transport fixes and env-handoff hardening | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 45d85092ab | 2026-12-20 | Jesus Lara | feat(dev-loop-feature-launcher-fixes-2): TASK-6685 — Count worker sessions rooted in any registered worktree | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 7f1b71740b | 2026-12-15 | Jesus Lara | feat(worker-coder-fallback-gate): HOTFIX-worker-coder-fallback-gate-2 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 684f414b5e | 2026-12-04 | Jesus Lara | feat(sdd-brief-worker-coder): TASK-6040 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 81168ad5d0 | 2026-12-01 | Juan2coder | fix(env-vars-sdd-worker-launch): review fixes — refuse an undeletable handoff, hermetic launch tests | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 6346a3494a | 2026-12-01 | Juan2coder | fix(env-vars-sdd-worker-launch): review fixes — spec message text, handoff cleanup window | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- d649d19900 | 2026-12-01 | Juan2coder | feat(env-vars-sdd-worker-launch): TASK-5837 — isolated worker env transport | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 50a86911ce | 2026-12-01 | Juan2coder | fix(env-vars-sdd-worker-launch): TASK-5836 test and fallback-dir fixes | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- e9ffdf275f | 2026-12-01 | Juan2coder | feat(env-vars-sdd-worker-launch): TASK-5836 — worker env validation and secure handoff (tests unrun) | `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
- 8046bdaa6a | 2026-12-19 | Jesus Lara | style(scripts-finalize-task-fixes): TASK-6646 — engine lint autofix | `packages/ai-parrot/src/parrot/self_/doctor.py`
- 1778dd6829 | 2026-12-19 | Jesus Lara | feat(scripts-finalize-task-fixes): TASK-6646 — merge gate resolves ruff like the lint gate; doctor reports a missing ruff | `packages/ai-parrot/src/parrot/self_/doctor.py`
- ebc2e6cf6a | 2026-12-17 | Arturo Martinez | style(flows-conventions-fixes): TASK-6560 — engine lint autofix | `packages/ai-parrot/src/parrot/self_/doctor.py`
- e219a42644 | 2026-12-17 | Arturo Martinez | feat(flows-conventions-fixes): TASK-6560 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/self_/doctor.py`
- 98f186a4ee | 2026-12-15 | Jesus Lara | changes on self doctor | `packages/ai-parrot/src/parrot/self_/doctor.py`
- 2a0e0119ce | 2026-12-15 | Jesus Lara | fix(self): diagnose the active environment in repo-only installs | `packages/ai-parrot/src/parrot/self_/doctor.py`
- 4889cd0d78 | 2026-12-15 | Jesus Lara | fix(launcher): refuse implicit installs into $HOME or a non-repository | `packages/ai-parrot/src/parrot/launcher.py`
- b707eeaff3 | 2026-12-16 | phenobarbital | Merge pull request #2406 (fix-install-root-install-root-home-guard) | merge; no file list printed

## Notes

- All commits are on `dev` (local HEAD); unmerged branches are covered by FG-006.
- An open feature (FEAT-1031, see FG-006) has a pending task that names `feature_launcher.py`.
