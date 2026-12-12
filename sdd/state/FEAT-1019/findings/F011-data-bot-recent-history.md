---
id: F011
query_id: Q041
type: git_log
intent: "Recent activity on the data bot (direction of travel, in-flight refactors)."
executed_at: 2026-12-12T01:12:00Z
duration_ms: 900
parent_id: null
depth: 0
merged_from: [FG-001]
---

# F011 — PandasAgent (`bots/data.py`) history, last 60 days

## Summary

47 commits touched `packages/ai-parrot/src/parrot/bots/data.py` in 60 days; the 25 newest span 2026-12-01 → 2026-12-11.
Dominant themes: FEAT-931 *pandas-agent-latency-and-dataset-router* (request-local session DatasetManager, request-tool
resolution, df_metadata, **Prophet frames**), FEAT-949 *agenttalk-dataset-context-profiles* (dataset-context isolation in
tools/REPL/PBAC), skill-mixin / skill-trigger caching fixes, FEAT-950 (inline A2UI path hides interactions), and a
2026-12-11 `invoke()` parity fix. All merged to dev; no open branch on the file.

## Citations

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `c1f8562920` 2026-12-11 — fix(basebot-invoke-parity): bare LLM call for internal routing; VoiceBot and PandasAgent invoke()

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `bb16d6210e` 2026-12-04 — fix(agenttalk-dataset-context-profiles): isolate dataset contexts in tools, REPL, PBAC and sessions

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `f4eb516f5c` 2026-12-03 — feat(a2ui-catalog-system-a-interactions): TASK-5972 — inline path hides interactions

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `e2022d21ae` 2026-12-02 — fix(pandas-agent-latency-and-dataset-router): TASK-5855 — request-tool resolution, mismatch envelope, one request-options type

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `56634ccc06` 2026-12-02 — fix(pandas-agent-latency-and-dataset-router): TASK-5854 — request-local dataframes, df_metadata and Prophet frames

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commit: `b3b00f61d2` 2026-12-02 — feat(pandas-agent-latency-and-dataset-router): TASK-5852 — request-local session DatasetManager

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commits: `14c9b88c3b`, `c49f0eef19`, `b55df0ca86` 2026-12-01/02 — feat(pandas-agent-latency-and-dataset-router): TASK-5849 / 5848 / 5847

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commits: `4616979ee8` (skill mixin fixes), `3033605527` (fix on skill resolver), `ba75132f58` / `5b7d1120a0` (skill-token-limit-and-trigger-caching: cached prompts in the data agent) 2026-12-01/02

- path: `packages/ai-parrot/src/parrot/bots/data.py`
  commits: `634ed58b93` (TASK-5803 PandasAgent persists every ask() return), `c7a219b854` / `ba83186e8a` (TASK-5817 output verdicts reused across answer and persistence) 2026-12-01

## Notes

<!-- from FG-001 -->
- Implication: the file is a hot spot (≈1 commit/day). A DataAnalystAgent should **derive from / extend** PandasAgent, not fork a copy;
  any spec must re-anchor against HEAD, and tasks editing `data.py` should be few and small.
- The reference report (§3) describes PandasAgent as of FEAT-750/755; it predates FEAT-931 (dataset router, request-local
  DatasetManager, latency tiers) and FEAT-949 (dataset context profiles). Those are already-merged capabilities the report treats as absent.
- Skills are already wired into the data agent (skill mixin / trigger-caching commits) — the "SKILL.md methodology layer" is likely reuse, not new.
- "Prophet frames" (TASK-5854) and "output verdicts" (TASK-5817) suggest forecasting and an answer-judging step already exist in some form.
- [cross-lane: type=grep, intent=locate Prophet / forecast code paths used by PandasAgent (TASK-5854 "Prophet frames") and the output-verdict judge (TASK-5817) — candidates to reuse for ForecastToolkit and the Verifier]
- [cross-lane: type=wiki_page, intent=sdd/specs/pandas-agent-latency-and-dataset-router.spec.md and agenttalk-dataset-context-profiles spec — what the dataset router / context profiles already provide]
