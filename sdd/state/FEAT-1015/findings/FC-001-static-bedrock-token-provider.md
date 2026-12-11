---
id: FC-001
query_id: Q010
type: read
intent: "Read _StaticBedrockTokenProvider and _build_client: the load_token signature and how the provider is registered."
executed_at: 2026-12-11T19:50:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-001 — `_StaticBedrockTokenProvider.load_token()` takes no arguments; it is the session `token_provider`

## Summary

`_StaticBedrockTokenProvider.load_token(self)` accepts no keyword arguments. `_build_client` registers an instance as the botocore session's `token_provider` component whenever a Bedrock API key is configured and no static SigV4 keypair is, and pins `signature_version="bearer"`. The comments still describe the project as pinned to botocore 1.35.x. The only unit test of the provider calls `load_token()` with no arguments, so it cannot catch a `signing_name=` call.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 195-220
  symbol: `_StaticBedrockTokenProvider`
  excerpt: |
    def load_token(self) -> _StaticBedrockTokenProvider:
        """Return self — this provider is its own (already-loaded) token."""
        return self

    async def get_frozen_token(self) -> Any:
        """Return the immutable token botocore's ``BearerAuth`` signs with."""
        return self._frozen

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  lines: 425-453
  symbol: `BedrockConverseBase._build_client`
  excerpt: |
    elif self._aws_bearer_token:
        ...
        # configured API key sat unused. It is also unsupported below
        # botocore 1.36 (this project pins 1.35.x), where reading
        # AWS_BEARER_TOKEN_* does not exist at all.
        ...
        session._session.register_component("token_provider", _StaticBedrockTokenProvider(self._aws_bearer_token))
        client_kwargs["config"] = client_kwargs["config"].merge(BotoConfig(signature_version="bearer"))

- path: `packages/ai-parrot/tests/clients/test_bedrock_credentials.py`
  lines: 148-155
  symbol: `test_static_token_provider_serves_the_configured_key`
  excerpt: |
    provider = _StaticBedrockTokenProvider("ABSK-TOKEN")
    frozen = await provider.load_token().get_frozen_token()

    assert frozen.token == "ABSK-TOKEN"

## Notes

- `test_get_client_pins_bearer_auth_scheme` (same file, 117-136) only asserts `client.meta.config.signature_version == "bearer"`; it never signs a request, so it does not reach `get_auth_token`.
- See FC-002 for the botocore call site that passes `signing_name`.
- The Mantle client does not use this provider (OpenAI SDK, `Authorization: Bearer` header) — FC-007.
