---
id: FC-002
query_id: Q010
type: read
intent: "Verify empirically where botocore calls a token provider's load_token and with which arguments (installed 1.35.36, lock-resolved 1.40.61, reported 1.41.5)."
executed_at: 2026-12-11T19:52:00Z
duration_ms: 0
parent_id: FC-001
depth: 1
---

# FC-002 — botocore ≥ 1.40.61 calls `provider.load_token(signing_name=...)`; 1.35.36 calls `load_token()`

## Summary

Inspected three botocore versions (the shared venv's, and two throwaway `uv run --no-project --with botocore==<v>` environments; nothing was installed into `.venv`). In 1.35.36 `Session.get_auth_token()` calls `provider.load_token()` with no arguments. In 1.40.61 and in 1.41.5 `get_auth_token(**kwargs)` first calls `provider.load_token(signing_name=signing_name)` when a signing name is passed, and botocore's own providers became `load_token(self, **kwargs)`. A provider whose `load_token` takes no keyword therefore raises `TypeError` on those versions. The defect is not specific to 1.41.5: `uv.lock` already resolves botocore 1.40.61, which has the same call.

## Citations

- path: `.venv/lib/python3.12/site-packages/botocore/session.py`
  lines: 520-529
  symbol: `Session.get_auth_token` (botocore 1.35.36, installed in the shared venv)
  excerpt: |
    if self._auth_token is None:
        provider = self._components.get_component('token_provider')
        self._auth_token = provider.load_token()
    return self._auth_token

- path: `~/.cache/uv/archive-v0/anaYUZT0wLNB43xu/lib/python3.12/site-packages/botocore/session.py`
  lines: 525-543
  symbol: `Session.get_auth_token` (botocore 1.40.61; identical line numbers in 1.41.5)
  excerpt: |
    def get_auth_token(self, **kwargs):
        provider = self._components.get_component('token_provider')

        signing_name = kwargs.get('signing_name')
        if signing_name is not None:
            auth_token = provider.load_token(signing_name=signing_name)
            if auth_token is not None:
                return auth_token

        if self._auth_token is None:
            self._auth_token = provider.load_token()

- path: `~/.cache/uv/archive-v0/anaYUZT0wLNB43xu/lib/python3.12/site-packages/botocore/tokens.py`
  lines: 172-174, 331, 354-359
  symbol: `TokenProviderChain.load_token` / `SSOTokenProvider.load_token` / `ScopedEnvTokenProvider.load_token` (1.40.61 and 1.41.5)
  excerpt: |
    def load_token(self, **kwargs):
        ...
            token = provider.load_token(**kwargs)
    ...
    def load_token(self, **kwargs):
        signing_name = kwargs.get("signing_name")

- path: `uv.lock`
  lines: 2647-2662, 4301-4317
  symbol: `aioboto3` / `aiobotocore` / `boto3` / `botocore` lock entries
  excerpt: |
    name = "aioboto3"      version = "15.5.0"
    name = "aiobotocore"   version = "2.25.1"
    name = "boto3"         version = "1.40.61"
    name = "botocore"      version = "1.40.61"

- path: `pyproject.toml`
  lines: 120-127
  symbol: `[tool.uv] override-dependencies` (boto block)
  excerpt: |
    # asyncdb[boto3] (<=2.16.4) pins aioboto3==13.2.0 / aiobotocore==2.15.2, i.e.
    # botocore 1.35.36, whose Bedrock Converse model predates `cachePoint`
    ...
    "aioboto3==15.5.0",
    "aiobotocore==2.25.1",

- path: `packages/ai-parrot-client-amazon/pyproject.toml`
  lines: 17
  symbol: `dependencies`
  excerpt: |
    "aioboto3>=13.2.0",

## Notes

- The shared `.venv` currently holds aioboto3 13.2.0 / aiobotocore 2.15.2 / botocore 1.35.36 (`uv pip list`), i.e. it does NOT match `uv.lock` (1.40.61). On this venv the bug is invisible; on a lock-faithful install it is live.
- `uv pip compile` for `aioboto3==15.5.0` resolves aiobotocore 2.25.1 + botocore 1.40.61; unpinned `aiobotocore` resolves 3.10.0 + botocore 1.43.117. The package's own floor (`aioboto3>=13.2.0`) allows any of these outside the workspace.
- Not run: an actual signed request on 1.40.61/1.41.5 (no reproduction of the `TypeError` traceback, only the call-site reading). The value of `signing_name` passed by the signer was not traced.
- In 1.41.5 `credentials.py:2580,2604` has another `load_token(self._session_name)` on a `_token_loader` (login credentials) — unrelated to the `token_provider` component.
- [cross-lane: type=git_log, intent=when did the root override move the lock to aioboto3 15.5.0 / botocore 1.40.61, and did the bearer-token code get re-tested then]
