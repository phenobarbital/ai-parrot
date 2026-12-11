---
id: FG-003
query_id: Q042
type: git_log
intent: "History of load_token / _StaticBedrockTokenProvider (pickaxe) — is a signing_name fix on any branch?"
executed_at: 2026-12-11T19:46:30Z
duration_ms: 1200
parent_id: null
depth: 0
---

# FG-003 — No commit on any ref ever added or removed `signing_name` under `packages/`

## Summary

`git log --all -S'signing_name' -- packages` returns no commits. The string has never existed in the package
sources or tests on any local or remote-tracking ref, so the botocore 1.41.5 `load_token(signing_name=...)`
incompatibility is unfixed everywhere (no pending branch carries a fix).

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/bedrock.py`
  symbol: `_StaticBedrockTokenProvider.load_token`
  excerpt: |
    git log --all -S'signing_name' --format='%h %ad %an | %s' -n 15 -- packages
    (no output)

## Notes

Absence proof only covers `packages/`; refs are as of the last fetch of this checkout.
