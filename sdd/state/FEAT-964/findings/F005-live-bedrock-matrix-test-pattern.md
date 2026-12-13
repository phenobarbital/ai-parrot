---
id: F005
query_id: Q011
type: read
intent: "Read the live Bedrock matrix test: the existing real-credential end-to-end pattern, its markers and env gates."
executed_at: 2026-12-04T11:44:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FC-005]
---

# F005 — Real-credential test pattern: real_llm marker, one probe list per surface

## Summary

`test_bedrock_live_matrix.py` is the established billable probe. It is marked
`pytest.mark.real_llm` + `asyncio`, skipped unless `PARROT_TEST_REAL_LLM=1`, and parametrized over two
lists: `CONVERSE_MODELS` (public ids resolved by `translate()`, via `BedrockConverseClient`) and
`MANTLE_MODELS` (Mantle-native ids passed verbatim, via `BedrockMantleClient`). An account/entitlement/
unknown-id error is classified `unavailable` and reported as SKIP, not FAIL; only unexpected errors fail.
`MAX_TOKENS = 256` because always-reasoning models spend completion budget before any visible text —
directly relevant to Ergo ("always reasons"). Adding Ergo to both lists answers, empirically, which surface
serves it and under which id. It is a connectivity probe only ("PONG"), not a coding-quality test.

## Citations

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  lines: 43-60
  symbol: `pytestmark`
  excerpt: |
    43 from parrot.clients.amazon.bedrock import BedrockConverseClient
    44 from parrot.clients.amazon.nova.mantle import BedrockMantleClient
    46 pytestmark = [pytest.mark.real_llm, pytest.mark.asyncio]
    58 PROMPT = "Reply with exactly one word: PONG"
    59 MAX_TOKENS = 256
    60 TIMEOUT_SECONDS = 60.0
  cited_by: FC-005

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  lines: 96-118
  symbol: `_missing_mantle_credentials`
  excerpt: |
    102     return bool(_conf_get("AWS_BEARER_TOKEN_BEDROCK") or AWS_NOVA_API_KEY)
    105 def _missing_converse_credentials() -> Optional[str]:
    106     if _bedrock_bearer_available() or _aws_sigv4_available():
    116     if BEDROCK_MANTLE_API_KEY or _bedrock_bearer_available():
    118     return "no Bedrock API key for Mantle (BEDROCK_MANTLE_API_KEY or AWS_NOVA_API_KEY)"
  cited_by: FC-005

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  lines: 125-150
  symbol: `_classify`
  excerpt: |
    125 _UNAVAILABLE_MARKERS = (
    126     "accessdenied",
    134     "validationexception",
    135     "model identifier is invalid",
    145 def _classify(exc: Exception) -> str:
  cited_by: FC-005

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  lines: 194-233
  symbol: `CONVERSE_MODELS`
  excerpt: |
    194 CONVERSE_MODELS = [
    217     "nova-2-lite",
    220     "qwen3-coder-480b-a35b",
    226 @pytest.mark.parametrize("model", CONVERSE_MODELS)
    227 async def test_bedrock_converse_model_live(model):
    232     client = BedrockConverseClient()
    233     await _probe_ask(client, model)
  cited_by: FC-005

- path: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
  lines: 243-265
  symbol: `MANTLE_MODELS`
  excerpt: |
    243 MANTLE_MODELS = [
    244     "openai.gpt-oss-120b",  # BedrockMantleClient._default_model
    245     # NOT "google.gemma-4-26b-a4b": confirmed live (2026-09-05) to 400 with
    246     # "isn't supported on this route" — not a valid id on Mantle's
    254     "qwen.qwen3-coder-480b-a35b-instruct",
    258 @pytest.mark.parametrize("model", MANTLE_MODELS)
  cited_by: FC-005

## Notes

<!-- from FC-005 -->
- Because a `ValidationException` / "model identifier is invalid" maps to SKIP, a wrong Ergo id would show
  as SKIPPED, not FAILED: the run output must be read, a green suite proves nothing.
- Docstring run command: `PARROT_TEST_REAL_LLM=1 pytest packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py -v -s`
  (`-k converse` / `-k mantle`). The gate itself lives in `tests/conftest.py` (not read here).
- No test in the repo exercises a model on a *coding task with tools* against live credentials; the
  nearest harness is the LSP pilot (FC-008).
