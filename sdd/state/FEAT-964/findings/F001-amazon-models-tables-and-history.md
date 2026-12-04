---
id: F001
query_id: Q007, Q019
type: read + git_log
intent: "Read the AmazonModel enum and its neighbours: members, ID prefixes (global./us.), capability tables that a new member must also enter."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-001, FG-001]
---

# F001 — Amazon model tables (AmazonModel / PUBLIC_TO_BEDROCK / REQUIRES_REGION_PREFIX) and how models were added

## Summary

**[FC-001]** `AmazonModel(str, Enum)` holds **public** ids (`"nova-2-lite"`, `"qwen3-coder-480b-a35b"`), one member per
key of `PUBLIC_TO_BEDROCK`; its own comment calls it "documentation convenience only" and says
`translate()` never consults it. The authoritative tables are `PUBLIC_TO_BEDROCK` (public id → Bedrock base
id) and `REQUIRES_REGION_PREFIX` (public id → default `global`/`us` prefix when the model has no in-region
access). `translate()` passes any already-prefixed id (`global.`, `us.` …) through verbatim and passes an
unknown public id through with a WARNING. `amazon.` is in `_PREFIXABLE_NAMESPACES`, so a bare
`amazon.<id>` is run through the repair step. No `ergo` entry exists in any of these tables.

**[FG-001]** 15 commits in 240 days (2026-06-10 → 2026-11-30), all by the repo owner. The module was born as
`packages/ai-parrot/src/parrot/models/bedrock_models.py`, moved to `clients/amazon/models.py`
(TASK-2845, 2026-09-04) and then to the `ai-parrot-client-amazon` satellite (TASK-2850). The most
recent model addition (`4cc517feca`, claude-fable-5-2) is the template for a new member: one line
each in `REQUIRES_REGION_PREFIX`, `PUBLIC_TO_BEDROCK` and `AmazonModel`, co-changed with the
dev-loop catalog, a pricing JSON, three test files and `scripts/sdd/token_audit.py`.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 358-402
  symbol: `AmazonModel`
  excerpt: |
    358 class AmazonModel(str, Enum):
    359     """Public model IDs known to :data:`PUBLIC_TO_BEDROCK` (documentation
    360     convenience only — see module note above; ``translate()`` accepts any
    361     string, not just these members)."""
    389     QWEN3_CODER_480B_A35B = "qwen3-coder-480b-a35b"
    401     NOVA_2_SONIC = "nova-2-sonic"
    402     NOVA_2_LITE = "nova-2-lite"
  cited_by: FC-001, FG-001

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 95-153
  symbol: `PUBLIC_TO_BEDROCK`
  excerpt: |
    128     # Qwen3 Coder — in-region only, no geo/global profile. This is the
    129     # bedrock-runtime id; the bedrock-mantle id is the suffix-less
    130     # "qwen.qwen3-coder-480b-a35b-instruct", which passes through untouched.
    132     "qwen3-coder-480b-a35b": "qwen.qwen3-coder-480b-a35b-v1:0",
    152     "nova-2-lite": "amazon.nova-2-lite-v1:0",
  cited_by: FC-001, FG-001

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 74-84
  symbol: `REQUIRES_REGION_PREFIX`
  excerpt: |
    74 REQUIRES_REGION_PREFIX: dict[str, str] = {
    75     "claude-opus-5": "global",  # no regional inference profile — global only
    79     "claude-fable-5-1": "global",  # same tier as Fable 5
    80     "claude-haiku-4-5": "us",  # geo access only via "us."
    83     "llama4-maverick-17b-instruct": "us",
  cited_by: FC-001, FG-001

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 49-65
  symbol: `_PREFIXABLE_NAMESPACES`
  excerpt: |
    49 _REGION_PREFIXES: tuple[str, ...] = ("us.", "eu.", "apac.", "au.", "global.")
    55 _VENDOR_NAMESPACES: tuple[str, ...] = (
    56     "minimax.", "zai.", "moonshotai.", "qwen.",
    65 _PREFIXABLE_NAMESPACES: tuple[str, ...] = ("anthropic.", "amazon.", "meta.")
  cited_by: FC-001

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 249-339
  symbol: `translate`
  excerpt: |
    316     bedrock_id = PUBLIC_TO_BEDROCK.get(public_id)
    317     if bedrock_id is None:
    318         logger.warning(
    319             "bedrock_models.translate: unknown public model ID %r — "
    320             "returning unchanged. Add it to PUBLIC_TO_BEDROCK to suppress "
    335     default_prefix = REQUIRES_REGION_PREFIX.get(public_id)
    336     if default_prefix:
    337         return f"{default_prefix}.{bedrock_id}"
  cited_by: FC-001

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1) and in e3b51996d3 (+8/-2)
  cited_by: FG-001

- path: `packages/ai-parrot/tests/models/test_bedrock_models.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+9)
  cited_by: FG-001

- path: `packages/ai-parrot/tests/flows/dev_loop/test_catalog.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1)
  cited_by: FG-001

- path: `tests/sdd_scripts/test_price_coverage.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+35)
  cited_by: FG-001

- path: `packages/ai-parrot/src/parrot/observability/cost/pricing/anthropic.json`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+8/-1) — pricing entry added with the model
  cited_by: FG-001

- path: `scripts/sdd/token_audit.py`
  lines: null
  symbol: null
  excerpt: |
    co-changed in 4cc517feca (+1)
  cited_by: FG-001

<!-- FG-001 -->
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

<!-- from FC-001 -->
- A new model therefore needs three coordinated entries here: an `AmazonModel` member (public id), a
  `PUBLIC_TO_BEDROCK` row (base id), and — if the base id is not callable in-region, as the AWS docs say
  of `amazon.ergo-1.0` — a `REQUIRES_REGION_PREFIX` row (`global` or `us`).
- Consumers of the enum: `BedrockConverseClient.models`, `NovaClient.models`, `BedrockMantleClient.models`
  (class attribute only), plus `packages/ai-parrot/tests/models/test_bedrock_models.py` (pins member values).
- Model ids in the Mantle surface are a separate spelling passed verbatim (see FC-002, FC-005).

<!-- from FG-001 -->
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
