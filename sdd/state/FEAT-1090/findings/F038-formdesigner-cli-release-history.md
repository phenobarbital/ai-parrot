---
id: F038
query_id: Q073
type: git_log
intent: "How parrot-formdesigner got its lazy parrot subcommand and release entry (FEAT-650)."
executed_at: 2026-12-27T13:53:06Z
duration_ms: 1245
parent_id: null
depth: 0
lane_ids: [FG-004]
---

# F038 — History of the formdesigner entries in release.yml, release.py and the parrot CLI

## Summary

No commit message that touches the three queried files mentions FEAT-650. Messages matching `formdesigner` on those paths are three `release.yml` commits: the build job was added on 2026-04-09, a skip-unchanged-packages publish change came on 2026-08-13, and a small edit on 2026-10-15. A content search (`-S formdesigner`) shows the string entered `packages/ai-parrot/src/parrot/cli/__init__.py` in one commit on 2026-10-24 (feature slug `a2ui-dialect-formbuilder`, TASK-4204) and `scripts/release.py` in one commit on 2026-08-22 (the commit that added the release command).

## Citations



## Notes

- The FEAT-650 attribution in the query intent is not confirmed by commit messages on these paths; the CLI entry arrived under the slug `a2ui-dialect-formbuilder`. Which FEAT id that slug carries was not looked up.
- The diffs were not read, so what "lazy subcommand" looks like in code is not established by this finding.
- [cross-lane: type=read, intent=read packages/ai-parrot/src/parrot/cli/__init__.py around the formdesigner registration and scripts/release.py package list to see the exact pattern]
- [cross-lane: type=grep, intent=which spec in sdd/specs carries the slug a2ui-dialect-formbuilder and whether it is FEAT-650]
