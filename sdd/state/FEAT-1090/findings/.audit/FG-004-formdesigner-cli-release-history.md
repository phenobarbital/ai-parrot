---
id: FG-004
query_id: Q073
type: git_log
intent: "How parrot-formdesigner got its lazy parrot subcommand and release entry (FEAT-650)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1245
parent_id: null
depth: 0
---

# FG-004 — History of the formdesigner entries in release.yml, release.py and the parrot CLI

## Summary

No commit message that touches the three queried files mentions FEAT-650. Messages matching `formdesigner` on those paths are three `release.yml` commits: the build job was added on 2026-04-09, a skip-unchanged-packages publish change came on 2026-08-13, and a small edit on 2026-10-15. A content search (`-S formdesigner`) shows the string entered `packages/ai-parrot/src/parrot/cli/__init__.py` in one commit on 2026-10-24 (feature slug `a2ui-dialect-formbuilder`, TASK-4204) and `scripts/release.py` in one commit on 2026-08-22 (the commit that added the release command).

## Citations

- d3b0a2f038 | 2026-04-09 | Jesus Lara | added the build-formdesigner to the loop | `.github/workflows/release.yml` (+27/-1)
- 25338ea44f | 2026-08-13 | Juan2coder | release: 0.25.35 — ship parrot-formdesigner 0.8.21; make PyPI publish skip unchanged packages | `.github/workflows/release.yml` (+8)
- 9dfd1c8989 | 2026-10-15 | Claude | feat(server-ui): serve login + agent chat at site root, admin under /admin | `.github/workflows/release.yml` (+2/-2)
- e3924f44dc | 2026-10-24 | Jesus Lara | feat(a2ui-dialect-formbuilder): TASK-4204 — engine-committed coder deliverable | `packages/ai-parrot/src/parrot/cli/__init__.py` (only commit that changes the count of "formdesigner" in this file)
- df49b30733 | 2026-08-22 | Jesus Lara | chore(claude): add release, worktree-cleanup, security commands and safety hooks | `scripts/release.py` (only commit that changes the count of "formdesigner" in this file)

## Notes

- The FEAT-650 attribution in the query intent is not confirmed by commit messages on these paths; the CLI entry arrived under the slug `a2ui-dialect-formbuilder`. Which FEAT id that slug carries was not looked up.
- The diffs were not read, so what "lazy subcommand" looks like in code is not established by this finding.
- [cross-lane: type=read, intent=read packages/ai-parrot/src/parrot/cli/__init__.py around the formdesigner registration and scripts/release.py package list to see the exact pattern]
- [cross-lane: type=grep, intent=which spec in sdd/specs carries the slug a2ui-dialect-formbuilder and whether it is FEAT-650]
