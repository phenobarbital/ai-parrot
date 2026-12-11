---
id: FW-002
query_id: Q002
type: wiki_page
intent: "Read the Bedrock Mantle wiki page: which base class, which API, how tools loop."
executed_at: 2026-12-11T20:32:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-002 — Mantle is a thin OpenAIBaseClient subclass: no boto, no Converse, no loop of its own

## Summary

`BedrockMantleClient` (`nova/mantle.py` L36-154) subclasses `OpenAIBaseClient` and only resolves
endpoint (`https://bedrock-mantle.{region}.api.aws/v1`) and API key (bearer; `BEDROCK_MANTLE_API_KEY`
→ `AWS_NOVA_API_KEY`). Every behaviour — `ask`, `ask_stream`, tool calling, retry — is the inherited
OpenAI-compatible machinery, unmodified. It has no SigV4/`aioboto3` path, so the botocore
`load_token(signing_name)` defect and the Converse `promptCaching` field cannot originate in it;
the tool-loop round limit for Mantle is whatever `OpenAIBaseClient` has. The wiki page says nothing
about tool-loop limits or prompt caching. The wiki page's "Related files" paths are stale
(pre-FEAT-523 location `packages/ai-parrot/src/parrot/clients/nova/mantle.py`).

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py`
  lines: 36-154
  symbol: `BedrockMantleClient`
  wiki_page_id: sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py#BedrockMantleClient
  excerpt: |
    class BedrockMantleClient(OpenAIBaseClient):
        """Client for Amazon Bedrock Mantle's OpenAI-compatible API.

        Resolves the Bedrock Mantle endpoint and API key, then delegates all
        completion/streaming/tool-calling behavior to the inherited
        ``OpenAIBaseClient`` machinery — no OpenAI machinery is reimplemented or
        overridden here.

- path: `wiki/clients/bedrock-mantle.md`
  lines: 21-34
  wiki_page_id: file:wiki/clients/bedrock-mantle.md (score 0.77)
  excerpt: |
    Amazon Bedrock's **Project Mantle** exposes an OpenAI-compatible API for
    Bedrock-hosted models (`openai.gpt-oss-120b`, `anthropic.claude-*`, …) at
    `https://bedrock-mantle.<region>.api.aws/v1`, authenticated with a Bedrock
    API key as a plain bearer token — no AWS SigV4 signing, no `aioboto3`.

- path: `wiki/clients/bedrock-mantle.md`
  lines: 49-56
  excerpt: |
    | `BEDROCK_MANTLE_API_KEY` | Dedicated Bedrock API key (bearer token) for Mantle | falls back to `AWS_NOVA_API_KEY` |
    | `AWS_NOVA_API_KEY` | Existing Bedrock API key (shared with `NovaClient`/`BedrockConverseBase`) | final API-key fallback |

- path: `wiki/clients/bedrock-mantle.md`
  lines: 112-121
  excerpt: |
    | `_default_model` | `"openai.gpt-oss-120b"` |
    | `_fallback_model` | `None` — no verified Mantle-servable fallback yet ...
    Model ids follow the `<vendor>.<model>` shape ... there is no `BedrockMantleModel` enum in v1.

- path: `wiki/clients/bedrock-mantle.md`
  lines: 128-133
  excerpt: |
    - No SigV4/`aioboto3` code path — Mantle authenticates with a bearer key only.
    - No Responses API (`client.responses.create`) — chat completions only.

- path: `packages/ai-parrot/src/parrot/clients/openai_base.py`
  symbol: `OpenAIBaseClient`
  wiki_page_id: referenced by file:wiki/clients/bedrock-mantle.md ("inherited `OpenAIBaseClient` machinery (FEAT-438)")

- path: `packages/ai-parrot/tests/clients/test_bedrock_mantle.py`
  symbol: `TestBedrockMantleClient`
  wiki_page_id: sym:packages/ai-parrot/tests/clients/test_bedrock_mantle.py#TestBedrockMantleClient (score 0.61)

## Notes

- Wiki line numbers for `bedrock-mantle.md` are approximate (page body, not a numbered read);
  the lines 23/28/51/55/130 were confirmed by grep.
- Related wiki pages: `wiki/clients/openai-compatible.md`, `wiki/clients/token-budgets.md` (FEAT-550
  budgets on Mantle / Bedrock).
- [cross-lane: type=grep, intent=confirm the loop condition and any round cap of OpenAIBaseClient.ask / ask_stream — this is the loop Mantle inherits (plan Q018)]
- Which models Mantle serves for the "Nova" live tests is not stated on the page (examples are
  `openai.gpt-oss-120b`, `anthropic.claude-*`); whether Nova ids are Mantle-servable is unverified here.
