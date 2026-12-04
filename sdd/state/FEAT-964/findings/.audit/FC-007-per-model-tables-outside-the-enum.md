---
id: FC-007
query_id: Q018
type: grep
intent: "Per-model capability / window / pricing / effort tables keyed by model ID that a new Bedrock model must enter."
executed_at: 2026-12-04T11:46:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-007 — Per-model tables a new Bedrock model touches (beyond models.py): windows, pricing, output caps, console catalog

## Summary

Four model-keyed tables exist outside `models.py`. (1) `MODEL_WINDOWS` in memory compaction — prefix-keyed
context windows; has no `amazon.`/`nova`/`qwen`/`ergo` prefix at all, so Bedrock non-Claude models already
fall to the default window. (2) `aws.bedrock.json` pricing — keyed by Mantle id, four rows, no Ergo.
(3) `MODEL_MAX_OUTPUT_TOKENS` in dev_loop `models/nova.py` — output clamp, optional. (4) `catalog.py`
`BACKENDS` nova `models=` — console pick-list, "append-only". `conf.py` holds nova default-model settings
(`DEV_LOOP_NOVA_*`) but no per-model table. Nothing in these tables validates a seat's model id; they only
affect budgeting, cost reporting and UI.

## Citations

- path: `packages/ai-parrot/src/parrot/memory/compaction/budget.py`
  lines: 43-64
  symbol: `MODEL_WINDOWS`
  excerpt: |
    43 MODEL_WINDOWS: Dict[str, int] = {
    44     "claude-": 200_000,
    45     "claude-fable-": 1_000_000,
    55     "gpt-4o": 128_000,
    60     "gemini-": 1_048_576,
    63     "mistral-large": 128_000,

- path: `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json`
  lines: 1-25
  symbol: `pricing`
  excerpt: |
    3     "last_updated": "2026-11-01",
    4     "source": "https://aws.amazon.com/es/bedrock/pricing/",
    8     "zai.glm-4.7-flash": {
    16     "mistral.devstral-2-123b": {

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`
  lines: 47-56
  symbol: `MODEL_MAX_OUTPUT_TOKENS`
  excerpt: |
    47 # Verified per-model output-token ceilings (AWS Bedrock model cards,
    48 # 2026-08-03, FEAT-405 Module 4). Models absent from this map are passed
    49 # through unclamped by ``effective_max_tokens()`` — "unknown" is not
    50 # treated as "wrong".

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 353-358
  symbol: `BACKENDS (nova entry)`
  excerpt: |
    353             # FEAT-486 additions (append-only — every id above is
    354             # unchanged): the console's second default dev-pool seat,
    355             # and the counter-reviewer model reachable over bedrock-mantle.
    357             "qwen.qwen3-coder-480b-a35b-v1:0",

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 514-520
  symbol: `AWS_NOVA_API_KEY`
  excerpt: |
    514 AWS_NOVA_API_KEY = config.get("AWS_NOVA_API_KEY", fallback=None)
    516 # BEDROCK_MANTLE_API_KEY — dedicated bearer key for BedrockMantleClient;
    517 #   falls back to AWS_NOVA_API_KEY above when unset (see mantle.py).
    520 BEDROCK_MANTLE_API_KEY = config.get("BEDROCK_MANTLE_API_KEY", fallback=None)

## Notes

- Ergo facts from the model card that would populate these: context 1,048,576; max output 131,072;
  $1 / $0.03 cached / $3 per MTok.
- The pricing JSON has no cached-input field in its existing rows (`input_per_1m`, `output_per_1m` only);
  whether the loader supports a cached rate was not checked.
- The shape of the cost loader and any test pinning `aws.bedrock.json` rows were not read (budget).
- `benchmarks/tool_optimizations/prices.yaml` is another price list (bedrock-converse keyed), used only by
  that benchmark.
