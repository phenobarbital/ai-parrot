---
id: FG-001
query_id: Q019
type: git_log
intent: "History of the Amazon models module: how earlier models (qwen, nova 2) were added."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-001 — Amazon models module history: adding a model touches three tables plus pricing and tests

## Summary

15 commits in 240 days (2026-06-10 → 2026-11-30), all by the repo owner. The module was born as
`packages/ai-parrot/src/parrot/models/bedrock_models.py`, moved to `clients/amazon/models.py`
(TASK-2845, 2026-09-04) and then to the `ai-parrot-client-amazon` satellite (TASK-2850). The most
recent model addition (`4cc517feca`, claude-fable-5-2) is the template for a new member: one line
each in `REQUIRES_REGION_PREFIX`, `PUBLIC_TO_BEDROCK` and `AmazonModel`, co-changed with the
dev-loop catalog, a pricing JSON, three test files and `scripts/sdd/token_audit.py`.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 75-78
  symbol: `REQUIRES_REGION_PREFIX`
  excerpt: |
    commit 4cc517feca 2026-11-30 feat(anthropic-upgrade): TASK-5751 — engine-committed coder deliverable
    @@ -75,6 +75,7 @@ REQUIRES_REGION_PREFIX: dict[str, str] = {
         "claude-fable-5": "global",  # geo IDs not published; global only
    +    "claude-fable-5-2": "global",

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 119-122
  symbol: `PUBLIC_TO_BEDROCK`
  excerpt: |
    commit 4cc517feca
    @@ -118,6 +119,7 @@ PUBLIC_TO_BEDROCK: dict[str, str] = {
    +    "claude-fable-5-2": "anthropic.claude-fable-5-2",

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 382-386
  symbol: `AmazonModel`
  excerpt: |
    commit 4cc517feca
    @@ -380,6 +382,7 @@ class AmazonModel(str, Enum):
    +    CLAUDE_FABLE_5_2 = "claude-fable-5-2"
         # Third-party models served on Bedrock
         LLAMA4_MAVERICK_17B_INSTRUCT = "llama4-maverick-17b-instruct"

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1) and in e3b51996d3 (+8/-2)

- path: `packages/ai-parrot/tests/models/test_bedrock_models.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+9)

- path: `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1)

- path: `tests/sdd_scripts/test_price_coverage.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+35)

- path: `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+8/-1) — pricing entry added with the model

- path: `scripts/sdd/token_audit.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1)

Per-commit entries (all touch only the models module unless noted above):

| SHA | Date | Message |
|---|---|---|
| 4cc517feca | 2026-11-30 | feat(anthropic-upgrade): TASK-5751 — engine-committed coder deliverable (9 files) |
| 3bd4ac9e7c | 2026-09-05 | new explanation over a2ui surfaces (+2/-2) |
| 14b548483c | 2026-09-05 | style: apply black formatting (post sdd-worker) |
| c00b575cdd | 2026-09-04 | TASK-2850 — satellites ai-parrot-client-anthropic, ai-parrot-client-amazon (pure rename) |
| 6a4e7dbcf2 | 2026-09-04 | TASK-2845 — convert bedrock+nova→amazon/ folders with their enums (rename + 71 lines) |
| 7c27900448 | 2026-09-02 | fixing the usage of LLMs in CLI console |
| ab84ffff0a | 2026-08-21 | wip: AWS Bedrock samples (+113/-9) |
| e3b51996d3 / 66953d7613 | 2026-08-05 | fix(dev-loop): default Nova Converse seats to native Nova models |
| 7742b6b7e5 | 2026-08-03 | fix(novaclient-dev-loop): address code-review findings |
| 43ede577ec | 2026-08-03 | TASK-2083 — Bedrock model-ID translation for the 2026 model generation (+85/-16) |
| f7340b9c72 | 2026-07-17 | TASK-1810 — Model catalog entries + 'nova' factory registration |
| 3672eb2f44 | 2026-07-17 | wip: nova model |
| 1132ce8816 | 2026-07-11 | TASK-1744 — Model ID Extensions for Nova and Multi-Provider |
| 82672186f7 | 2026-06-10 | fix(feat-232): region_prefix, packaging, headers, typing |

## Notes

- Commit `e3b51996d3` (message body) records two Bedrock facts relevant to a new native Amazon
  model: Anthropic IDs on Bedrock need a per-account use-case form, native Amazon IDs do not; and
  Nova 2 Lite "has no in-region access" so its `us.` prefix is mandatory — the same shape the web
  search reports for Ergo (`global.` / `us.`, bare ID → 400).
- The pricing file for an Amazon-native model was NOT observed in this lane (4cc517feca touched
  `anthropic.json` because the model was a Claude one).
  [cross-lane: type=glob, intent=list packages/ai-parrot/src/parrot/observability/cost/pricing/*.json to find the file that prices amazon.* / qwen.* models]
  [cross-lane: type=read, intent=read tests/sdd_scripts/test_price_coverage.py to see whether a new AmazonModel member without a price entry fails the suite]
  [cross-lane: type=read, intent=read packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py — it co-changes with every model addition]
- This lane did not see a commit that added `qwen.qwen3-coder-480b-a35b-instruct` to the models
  module within the 15-commit window; whether that ID is in `AmazonModel` at all is for the
  codebase lane.
