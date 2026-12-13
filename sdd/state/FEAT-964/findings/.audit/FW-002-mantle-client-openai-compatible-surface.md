---
id: FW-002
query_id: Q003
type: wiki_page
intent: "API outline of the Mantle client, the surface the nova seat credentials point at."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-002 — BedrockMantleClient: OpenAI-compatible Bedrock surface, bearer API key

## Summary

`BedrockMantleClient(OpenAIBaseClient)` only resolves endpoint
(`https://bedrock-mantle.{region}.api.aws/v1`, default region `us-east-1`) and API key
(`BEDROCK_MANTLE_API_KEY`, then `AWS_NOVA_API_KEY`); all completion/tool-calling machinery is
inherited. It imports `AmazonModel` from `..models`. It coexists with the boto/Converse clients
(`BedrockConverseClient`, `NovaClient`). A wrong region shows up as a DNS/connection error, not
an auth error. Whether Ergo is served on Mantle (vs Converse only) is NOT answered by the wiki.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`
  lines: n/a (wiki page, module docstring + class head)
  symbol: `BedrockMantleClient`
  wiki: `file:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py` (Q003 page; score 0.75 in orientation query)
  excerpt: |
    from ...openai_base import OpenAIBaseClient
    from ..models import AmazonModel

    class BedrockMantleClient(OpenAIBaseClient):
        """Client for Amazon Bedrock Mantle's OpenAI-compatible API.
        Endpoint resolution (first match wins): explicit base_url; BEDROCK_MANTLE_BASE_URL;
        https://bedrock-mantle.{region}.api.aws/v1 ...
        API-key resolution: api_key kwarg; BEDROCK_MANTLE_API_KEY; AWS_NOVA_API_KEY

## Notes

- The web source in `source.md` documents Ergo for the **Converse** API with a `global.`/`us.`
  prefix; the existing coding seat runs on **Mantle** with unprefixed IDs (see FW-003). Which
  surface serves Ergo is the key live-probe question.
- [cross-lane: type=read, intent=in mantle.py find how AmazonModel is used (default/fallback model ids) and whether an inference-profile prefix would be passed through unchanged]
