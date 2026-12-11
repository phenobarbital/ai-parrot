---
id: FW-004
query_id: Q005
type: wiki_query
intent: "Locate the Nova Converse client and the Nova model catalog (Nova, Nova 2, Nova Lite ids)."
executed_at: 2026-12-11T20:32:08Z
duration_ms: 0
parent_id: null
depth: 0
---

# FW-004 — Nova pointers: NovaClient (FEAT-315) on Converse, Nova coding seat on Mantle, live matrix test exists

## Summary

The wiki (namespace local) returns module-level pointers only, no model ids. `NovaClient` is the
unified Amazon Nova client (FEAT-315, `sdd/specs/novaclient-amazon-aws.spec.md`; catalog/factory
registration in TASK-1810) on the SigV4/boto Converse path; the amazon distribution has an
aggregator `amazon/client.py` and its own `pyproject.toml`. The dev-loop Nova coding seat
(`NovaCodeDispatcher`) runs on `bedrock-mantle`, never on Converse (FEAT-964 findings). A live
Bedrock model-support matrix test already exists (`test_bedrock_live_matrix.py`, surfaced by Q007).

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/client.py`
  wiki_page_id: file:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/client.py (score 34.13)
  excerpt: |
    Amazon provider aggregator module (FEAT-523 folder convention, TASK-2845).

- path: `packages/ai-parrot-client-amazon/pyproject.toml`
  wiki_page_id: file:packages/ai-parrot-client-amazon/pyproject.toml (score 34.28)

- path: `sdd/specs/novaclient-amazon-aws.spec.md`
  wiki_page_id: file:sdd/specs/novaclient-amazon-aws.spec.md (score 37.93)

- path: `sdd/tasks/completed/TASK-1810-nova-catalog-factory.md`
  wiki_page_id: file:sdd/tasks/completed/TASK-1810-nova-catalog-factory.md (score 41.50)
  excerpt: |
    TASK-1810: Model catalog entries + 'nova' factory registration

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  symbol: `NovaCodeDispatcher`
  wiki_page_id: file:packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py (score 34.68)
  excerpt: |
    NovaCodeDispatcher — local coding-agent loop bound to bedrock-mantle.

- path: `sdd/state/FEAT-964/findings/F002-nova-seat-runs-on-bedrock-mantle.md`
  wiki_page_id: file:sdd/state/FEAT-964/findings/F002-nova-seat-runs-on-bedrock-mantle.md (score 38.52)
  excerpt: |
    F002 — The nova coding seat runs on Bedrock Mantle (OpenAI-compatible), never Converse

- path: `wiki/sdd-tooling/dev_loop/nova-backend.md`
  wiki_page_id: file:wiki/sdd-tooling/dev_loop/nova-backend.md (score 35.48)

- path: `examples/agents/aws/README.md`
  wiki_page_id: file:examples/agents/aws/README.md (score 34.49)

## Notes

- Stub-level evidence only (medium confidence at best): no page was opened for model ids.
- [cross-lane: type=grep, intent=Nova / Nova 2 / Nova Lite model ids and cache capability flags in packages/ai-parrot-client-amazon (plan Q030); NovaClient file path (plan Q016/Q029)]
- A blast-radius consequence for the round limit: a change to the `OpenAIBaseClient` loop (to cover
  Mantle) also changes the dev-loop Nova coding seat, which is a long multi-round coding loop.
