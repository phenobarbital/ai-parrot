---
id: FG-001
query_id: Q040
type: git_log
intent: "Recent history of the Bedrock client: who changed the tool loop, auth and cache code and when."
executed_at: 2026-12-11T19:45:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-001 — Recent history of bedrock.py (60 days)

## Summary

13 commits in 60 days, 5 of them on 2026-12-11 (very active file). Themes: prompt-cache fix (PR #2357),
request-scoped tools, retry policy (FEAT-968 lineage), model retirements, Ergo temperature. No commit in the
window mentions a tool-loop round limit, `max_iterations`, or the bearer-token provider.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  symbol: `BedrockConverseBase`
  commits:
    - `167cb9ecd3` 2026-12-11 phenobarbital — Merge pull request #2357 from phenobarbital/fix-bedrockcache-bedrock-prompt-cache
    - `48a41a0557` 2026-12-11 Jesus Lara — fix(bedrock): make prompt caching work on the Converse client
    - `00f6951e50` 2026-12-11 Jesus Lara — fix: support strict to_json schemas and Bedrock Haiku 5.5
    - `119831ea15` 2026-12-11 Jesus Lara — fix: close the UNPIVOT filter bypass and the gaps in request-scoped tools
    - `f41a9ad03b` 2026-12-11 Jesus Lara — fix(clients): bind per-call tools to the request instead of registering them
    - `27a3664f9f` 2026-12-09 Jesus Lara — fix(bedrock): omit temperature for Amazon Ergo
    - `cf63ba6072` 2026-12-07 Jesus Lara — fix(amazon-models): retire seven end-of-life Bedrock models
    - `13ce40cbf4` 2026-12-04 Juan2coder — fix(abstractbot-resilience-policy): review — retry coverage under a policy
    - `261d8e0f38` 2026-12-04 Juan2coder — feat(abstractbot-resilience-policy): TASK-6078 — Bedrock wire call retry policy
    - `f2ca40da16` 2026-12-04 Jesus Lara — fix(hitl-audit): TASK-5987 review fixes
    - `6231b94f86` 2026-11-17 Jesus Lara — feat(chatstorage-turn-record-gaps): HOTFIX-…-4
    - `aaee16b4b5` 2026-11-01 Jesus — fix(unified-usage): TASK-5079 — client cache/reasoning counters
    - `9da2063530` 2026-10-17 Jesus — changes in aws bedrock client

## Notes

The file is a merge-conflict hotspot: any FEAT-1015 change to `ask()` / `ask_stream()` lands next to same-day
edits (request-scoped tools, cache hints) and next to the pending FEAT-1013 work in core.
