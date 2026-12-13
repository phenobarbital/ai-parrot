---
id: F007
query_id: Q006
type: wiki_query
intent: "Prior coding-model benchmark or seat-qualification work to reuse for the 4-way comparison."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: null
depth: 0
merged_from: [FW-006]
---

# F007 — No same-task model-comparison harness in the wiki; nearest pattern is the live-probe qualification registry

## Summary

Three wiki queries ("coder seat qualification benchmark model comparison", "LLM judge compare
generated code candidates", "coder feedback report model reliability suspension") surface NO
harness that gives the same coding task to several models and judges the outputs. Nearest
neighbours: (a) the FEAT-550 strict-qualification registry for Bedrock/Mantle token budgets,
which ships EMPTY and is filled only after an opt-in live probe whose evidence is committed
under artifacts/logs — a reusable *pattern* for "live probe → committed evidence"; (b)
`CoderSuspensionStore` / `SddCoderToolkit` feedback, which is operational history; (c)
unrelated `judge_*` structured-LLM helpers in bookstore/manuals. The benchmark is new work.

## Citations

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget_qualifications.py`
  lines: n/a (wiki page, full content shown)
  symbol: `STRICT_QUALIFICATIONS`
  wiki: `file:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget_qualifications.py` (score 1.00)
  excerpt: |
    Ships EMPTY on purpose: on the inspected environment (botocore 1.35.36, openai 3.3.1)
    no model/route/SDK combination is qualified for strict admission. Records are only
    added after an opt-in live probe (see examples/clients/smoke/smoke_token_budget_qualification.py).
    class QualificationKey:  model, endpoint, route ("converse"|"invoke_model"|"chat_completions"), ...
    STRICT_QUALIFICATIONS: tuple[QualificationRecord, ...] = ()
  cited_by: FW-006

- path: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py`
  lines: n/a
  symbol: `MantleBudgetAdapter`
  wiki: `sym:packages/ai-parrot-client-amazon/src/parrot/clients/amazon/budget.py#MantleBudgetAdapter` (score 0.97)
  excerpt: |
    Chat Completions (Bedrock Mantle) counting and usage normalization; estimated mode only
    until qualified (spec §3 M5).
  cited_by: FW-006

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py`
  lines: n/a
  symbol: `CoderSuspensionStore`
  wiki: `sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/coder_suspensions.py#CoderSuspensionStore` (score 0.98)
  excerpt: |
    Shared-repository operational history, separate from reviewed code feedback.
  cited_by: FW-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py`
  lines: n/a
  symbol: `SddCoderToolkit`
  wiki: `sym:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py#SddCoderToolkit` (score 1.00)
  excerpt: |
    Orchestration and correction feedback for sdd-worker; every result is a CoderResult.
  cited_by: FW-006

## Notes

<!-- from FW-006 -->
- Absence is from lexical wiki search only; the codebase lane's Q023 grep (benchmark|qualif in
  dev_loop + scripts) is the confirming check.
- `examples/clients/smoke/smoke_token_budget_qualification.py` is named by the registry docstring
  as the live-probe script — not verified to exist by this lane.
- [cross-lane: type=glob, intent=confirm examples/clients/smoke/ exists and list its live smoke scripts as a home/pattern for the Ergo live probe]
