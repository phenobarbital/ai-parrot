---
id: FG-005
query_id: Q044
type: git_log
intent: "History of boto pins in the amazon client pyproject, and history of the Mantle client (Q045)."
executed_at: 2026-12-11T19:47:30Z
duration_ms: 1300
parent_id: null
depth: 0
---

# FG-005 — amazon-client pyproject: only release bumps + one deps remediation; Mantle client is stable

## Summary

Q044: in 120 days `packages/ai-parrot-client-amazon/pyproject.toml` changed only through release bumps
(v1.2.2 … v3.0.0), plus `746219f7d0` (2026-12-11, Dependabot remediation) and `36500d41f1` (2026-11-25, deps
build fix) — the two commits that could have moved a boto pin; their diffs were not inspected (budget).
Q045: `nova/mantle.py` has 7 commits in 120 days; the last functional one is `d3fa1e275e` (2026-09-11,
TASK-3142, MantleBudgetAdapter + per-attempt hooks in `OpenAIBaseClient._chat_completion`), which confirms
Mantle's request loop lives in `OpenAIBaseClient`. Q046 (25-round cap pickaxe) skipped: git budget exhausted.

## Citations

- path: `packages/ai-parrot-client-amazon/pyproject.toml`
  commits:
    - `504ee4414c` 2026-12-11 Jesus Lara — chore: release v3.0.0
    - `746219f7d0` 2026-12-11 Jesus Lara — fix(deps): remediate high and moderate Dependabot alerts
    - `8541220e53` 2026-12-07 Jesus Lara — chore: release v2.3.0
    - `f9f6709983` 2026-12-02 Jesus Lara — chore: release v2.2.0
    - `36500d41f1` 2026-11-25 Jesus Lara — chore(deps): fix fresh-machine `make develop` build failures

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`
  symbol: `BedrockMantleClient`
  commits:
    - `cf63ba6072` 2026-12-07 Jesus Lara — fix(amazon-models): retire seven end-of-life Bedrock models
    - `ab2824c36d` 2026-10-17 Jesus — fix locale injection
    - `d3fa1e275e` 2026-09-11 Jesus Lara — feat(token-budget-bedrock): TASK-3142 — MantleBudgetAdapter, Mantle opt-in and per-attempt hooks in OpenAIBaseClient._chat_completion
    - `ed4dd83425` 2026-09-05 Jesus Lara — fixes under bedrock definition
    - `c00b575cdd` 2026-09-04 Jesus — feat(pep-420-llm-clients): TASK-2850 — satellites ai-parrot-client-anthropic, ai-parrot-client-amazon

## Notes

v3.0.0 was released on 2026-12-11, the same day as the prompt-cache fix (see FG-002: no tag contains the fix).
[cross-lane: type=grep, intent=read the boto/aioboto3/botocore pins in packages/ai-parrot-client-amazon/pyproject.toml and uv.lock — which botocore does the lock resolve, and does aiobotocore's pin even allow 1.41.5?]
[cross-lane: type=grep, intent=locate the 25-round cap constant in bedrock.py ask_stream (Q046 not run)]
