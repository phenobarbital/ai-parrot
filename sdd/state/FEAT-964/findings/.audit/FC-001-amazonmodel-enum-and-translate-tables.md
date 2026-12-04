---
id: FC-001
query_id: Q007
type: read
intent: "Read the AmazonModel enum and its neighbours: members, ID prefixes (global./us.), capability tables that a new member must also enter."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — AmazonModel is a non-authoritative mirror of PUBLIC_TO_BEDROCK; `amazon.` ids are "prefixable"

## Summary

`AmazonModel(str, Enum)` holds **public** ids (`"nova-2-lite"`, `"qwen3-coder-480b-a35b"`), one member per
key of `PUBLIC_TO_BEDROCK`; its own comment calls it "documentation convenience only" and says
`translate()` never consults it. The authoritative tables are `PUBLIC_TO_BEDROCK` (public id → Bedrock base
id) and `REQUIRES_REGION_PREFIX` (public id → default `global`/`us` prefix when the model has no in-region
access). `translate()` passes any already-prefixed id (`global.`, `us.` …) through verbatim and passes an
unknown public id through with a WARNING. `amazon.` is in `_PREFIXABLE_NAMESPACES`, so a bare
`amazon.<id>` is run through the repair step. No `ergo` entry exists in any of these tables.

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

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 95-153
  symbol: `PUBLIC_TO_BEDROCK`
  excerpt: |
    128     # Qwen3 Coder — in-region only, no geo/global profile. This is the
    129     # bedrock-runtime id; the bedrock-mantle id is the suffix-less
    130     # "qwen.qwen3-coder-480b-a35b-instruct", which passes through untouched.
    132     "qwen3-coder-480b-a35b": "qwen.qwen3-coder-480b-a35b-v1:0",
    152     "nova-2-lite": "amazon.nova-2-lite-v1:0",

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 74-84
  symbol: `REQUIRES_REGION_PREFIX`
  excerpt: |
    74 REQUIRES_REGION_PREFIX: dict[str, str] = {
    75     "claude-opus-5": "global",  # no regional inference profile — global only
    79     "claude-fable-5-1": "global",  # same tier as Fable 5
    80     "claude-haiku-4-5": "us",  # geo access only via "us."
    83     "llama4-maverick-17b-instruct": "us",

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`
  lines: 49-65
  symbol: `_PREFIXABLE_NAMESPACES`
  excerpt: |
    49 _REGION_PREFIXES: tuple[str, ...] = ("us.", "eu.", "apac.", "au.", "global.")
    55 _VENDOR_NAMESPACES: tuple[str, ...] = (
    56     "minimax.", "zai.", "moonshotai.", "qwen.",
    65 _PREFIXABLE_NAMESPACES: tuple[str, ...] = ("anthropic.", "amazon.", "meta.")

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

## Notes

- A new model therefore needs three coordinated entries here: an `AmazonModel` member (public id), a
  `PUBLIC_TO_BEDROCK` row (base id), and — if the base id is not callable in-region, as the AWS docs say
  of `amazon.ergo-1.0` — a `REQUIRES_REGION_PREFIX` row (`global` or `us`).
- Consumers of the enum: `BedrockConverseClient.models`, `NovaClient.models`, `BedrockMantleClient.models`
  (class attribute only), plus `packages/ai-parrot/tests/models/test_bedrock_models.py` (pins member values).
- Model ids in the Mantle surface are a separate spelling passed verbatim (see FC-002, FC-005).
