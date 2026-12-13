---
id: FG-001
query_id: Q030
type: git_log
intent: "Recent activity on the Teams HITL channel and card renderer"
executed_at: 2026-12-08T16:54:57Z
duration_ms: 400
parent_id: null
depth: 0
---

# FG-001 — Recent activity on the Teams HITL channel and card renderer

## Summary

On `origin/dev`, 10 non-merge commits touched `teams.py` / `hitl_cards.py` in the last 90 days, all between 2026-12-03 and 2026-12-04, all by Jesus Lara. Two themes: (a) webhook hardening on 2026-12-03 (auth exclusion, `MSTEAMS_HITL_*` env names, single-tenant bots, 401 log line, CORS; PRs #2245/#2246) and (b) FEAT-951 `hitl-audit` TASK-5991 plus its review fixes on 2026-12-04, which edited both files. No commit in the window changes card-update / `update_activity` behavior by subject. Before the window the files were last touched by the original FEAT-205 work (2026-05-29, see FG-003).

## Citations

- path: `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  commit: `664b0e5084` · 2026-12-04 · Jesus Lara
  message: "style(hitl-audit): FEAT-951 — full lint pass"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `2220f57430` · 2026-12-04 · Jesus Lara
  message: "fix(hitl-audit): resolve deferred major review findings"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `dbec0db7e9` · 2026-12-04 · Jesus Lara
  message: "fix(hitl-audit): TASK-5991 review fixes"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `cd45746a3a` · 2026-12-04 · Jesus Lara
  message: "style(hitl-audit): TASK-5991 — engine lint autofix"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `0164bf68d2` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5991 — engine-committed coder deliverable"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`, `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  commit: `d00b49533b` · 2026-12-04 · Jesus Lara
  message: "style(hitl-audit): TASK-5991 — engine lint autofix"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`, `packages/ai-parrot-integrations/src/parrot/integrations/msteams/hitl_cards.py`
  commit: `bc4d717cb9` · 2026-12-04 · Jesus Lara
  message: "feat(hitl-audit): TASK-5991 — engine-committed coder deliverable"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `5f80dfc097` · 2026-12-03 · Jesus Lara
  message: "fix(teams-hitl): enrol the HITL webhook route in the app's CORS table"
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `26d8fa9532` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-teams-channel): answer 401 with one log line when the webhook rejects a request" (merged by `d4194a51e1`, PR #2246)
- path: `packages/ai-parrot-integrations/src/parrot/human/channels/teams.py`
  commit: `492a596fb5` · 2026-12-03 · Jesus Lara
  message: "fix(hitl-teams-channel): exclude the webhook from auth, MSTEAMS_HITL_* env names, single-tenant bots"

## Notes

- Issue #2305 was found on `dev` @ `fd98012dfd`; the FEAT-951 commits above may post-date it, so line numbers quoted in the issue (teams.py ~L330/~L364, L509–522, L597–679) can have shifted.
- [cross-lane: type=read, intent=confirm what TASK-5991 (bc4d717cb9 / 0164bf68d2) changed in teams.py and hitl_cards.py — audit attribution hooks that a card-update path must keep]
