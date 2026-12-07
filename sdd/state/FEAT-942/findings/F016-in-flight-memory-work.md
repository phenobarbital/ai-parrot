---
id: F016
query_id: Q064
type: git_log
intent: "Open or unmerged memory feature branches / specs that could collide; history of the source document."
executed_at: 2026-12-03T01:54:33Z
duration_ms: 900
parent_id: null
depth: 0
lane_ids: [FG-004]
---

# F016 — No in-flight feature touches memory/{user,dream,agent_memory,unified}; source doc has one commit (covers Q064 and Q065)

## Summary

Every memory-related per-spec index has `completed_at` set (FEAT-055, 390, 571, 892, 903, 904, 907, 889, 921, 930). Among already-fetched remote branches not merged into origin/dev, only `origin/feat-481-fireflies-wiki-knowledgebase-agent` (last commit 2026-09-18, one commit under the memory paths) differs, and it predates the FEAT-892 rewrite. Locally, only two per-attempt coder branches of the finished tool-episode-user-text hotfix remain. The FEAT-887 worktrees (sdd-experience-memory) are SDD tooling, not `parrot/memory`. The source document was added by a single commit with an unrelated message.

## Citations

- path: `sdd/tasks/index/agent-brain.json`
  commit: abe6a6b9bd, b917b645d5 2026-12-01 — sdd: start FEAT-889 — agent-brain (9 tasks, later 16); index completed 2026-12-01
- path: `sdd/tasks/index/episodic-cache-fixes.json`
  commit: 5e4eaa1f36, 00ffa9940d, 71cce9d626 2026-12-01 — spec, 3 tasks and close for FEAT-930
- path: `sdd/tasks/index/agent-memory-factory-fixes.json`
  commit: 869880d0c9, a1e8f53aba, 5c0bfbcf3f 2026-11-17 — FEAT-907 spec, tasks, completion
- path: `sdd/tasks/index/user-memory-recall-e2e.json`
  commit: a557fa19b8, dafe87572d 2026-11-16; cd911451ce 2026-11-17 — FEAT-904, 11 tasks; TASK-5732 closed as partial (6854c316af)
- path: `sdd/tasks/index/user-memory-recall-e2e.json`
  commit: 5918ecfed1 2026-11-16 — sdd: preserve 10 percent memory context headroom for FEAT-904
- path: `sdd/proposals/memory-overlay.proposal.md`
  commit: fda05aaeb4 2026-12-02 Jesus Lara — "fix google tests" — +577 lines, file added

## Notes

- Scope of the unmerged-branch check: fetched refs only (no network); branches pushed by other sessions since the last fetch are not visible.
- TASK-5732 of FEAT-904 was closed "partial" — its Completion Note may name a recall gap still open.
- `5918ecfed1` records a decision to keep 10 % context headroom for memory blocks; new `pending_intentions` / `user_schemas` blocks must fit inside that budget rule.
- [cross-lane: type=read, intent=read the Completion Note of TASK-5732 (user-memory-recall-e2e) for the partial item]
- [cross-lane: type=grep, intent=find the 10 percent memory-context headroom rule in unified/context.py or agent_memory/models.py]
