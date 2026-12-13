---
id: FG-003
query_id: Q026
type: git_log
intent: "History of the nova dispatcher: recent fixes that a new Amazon model would inherit."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FG-003 — Nova dispatcher history: quiet since 2026-09-05; the credential and default-model rules date from August

## Summary

15 commits in the 180-day window (2026-08-03 → 2026-09-05); nothing has touched the file in the
last three months, so the dispatcher is stable. The substantive changes are the August
novaclient-dev-loop series (reviewer dispatcher, PR-summary seat, credential rule) and
`e3b51996d3`, which introduced `NOVA_DEFAULT_CONVERSE_MODEL` and co-changed
`docs/dev_loop/nova-backend.md`, `conf.py` and `flows/dev_loop/catalog.py`. September commits are
import-path moves (PEP 420 client split) and formatting.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: null
  symbol: `NOVA_DEFAULT_CONVERSE_MODEL`
  excerpt: |
    commit e3b51996d3 2026-08-05 fix(dev-loop): default Nova Converse seats to native Nova models
    "Both seats now default to `us.amazon.nova-2-lite-v1:0` via the new
    `NOVA_DEFAULT_CONVERSE_MODEL` constant ... The `us.` geo prefix is mandatory:
    Nova 2 Lite has no in-region access."
    files: docs/dev_loop/nova-backend.md (+29/-11), packages/ai-parrot/src/parrot/conf.py (+26/-5),
           flows/dev_loop/catalog.py (+6/-2), dispatchers/nova.py (+92/-11)

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: null
  symbol: null
  excerpt: |
    commit e3b51996d3: "conf.py duplicates the literal rather than importing it (conf.py is
    foundational and must not pull in parrot.flows); test_nova_profiles.py pins the two copies
    equal so they cannot drift."

- path: `docs/dev_loop/nova-backend.md`
  lines: null
  symbol: null
  excerpt: |
    co-changed in e3b51996d3 — the operator doc for the nova backend

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`
  lines: null
  symbol: `NovaAdversarialReviewDispatcher`
  excerpt: |
    commit 099b3a46f0 2026-08-03 feat(novaclient-dev-loop): TASK-2087 —
    NovaAdversarialReviewDispatcher read-only reviewer (+178/-1)

Per-commit entries (each touches nova.py; other files not expanded except e3b51996d3):

| SHA | Date | Message | nova.py |
|---|---|---|---|
| 14b548483c | 2026-09-05 | style: apply black formatting (post sdd-worker) | +3 |
| a0471ded2d | 2026-09-04 | TASK-2846 — hard-cut every provider-enum import outside parrot/clients/ | +16/-3 |
| 6a4e7dbcf2 | 2026-09-04 | TASK-2845 — convert bedrock+nova→amazon/ folders with their enums | +4/-4 |
| 6845bb8cb6 | 2026-09-04 | TASK-2842 — convert gpt.py + Codex to parrot/clients/openai/ | +1/-1 |
| 393317e137 | 2026-09-02 | fix(dev-loop-dispatch-event-legibility): address code-reviewer findings | +8 |
| cc304eb545 | 2026-09-02 | style: apply black formatting | +12/-25 |
| a331e5878e | 2026-09-02 | TASK-2728 — LLM-family payload parity + labels | +3 |
| 3e998c342d | 2026-09-01 | fix(dev-loop): stop the LLM coding loop burning its turn budget on dead tools | +3/-1 |
| 22ea6d7de3 | 2026-08-21 | fix(openai-compatible-clients): address code-review findings | +23/-8 |
| e3b51996d3 / 66953d7613 | 2026-08-05 | fix(dev-loop): default Nova Converse seats to native Nova models | +92/-11 |
| 0a06518bc6 | 2026-08-03 | fix(novaclient-dev-loop): mechanical-seat opt-in must not use generic AWS creds | +26/-15 |
| 7742b6b7e5 | 2026-08-03 | fix(novaclient-dev-loop): address code-review findings | +39/-3 |
| c102c204e7 | 2026-08-03 | TASK-2092 — Haiku PR-body enrichment | +65 |
| 099b3a46f0 | 2026-08-03 | TASK-2087 — NovaAdversarialReviewDispatcher read-only reviewer | +178/-1 |

## Notes

- `0a06518bc6` ("must not use generic AWS creds") signals a deliberate credential rule for nova
  seats; which env vars a seat may use is only visible in the source.
  [cross-lane: type=read, intent=in dispatchers/nova.py find the credential-resolution block (BEDROCK_MANTLE_API_KEY / AWS_NOVA_API_KEY vs generic AWS creds) and state which surface (Converse or Mantle) the coding seat calls]
- `22ea6d7de3` (openai-compatible-clients) and the existence of a separate `dispatchers/mantle.py`
  suggest the coding seat may run over the OpenAI-compatible surface rather than Converse; this
  lane cannot confirm it. The Ergo docs found by web search describe the Converse API with
  `global.amazon.ergo-1.0`, so the surface question is material.
- `3e998c342d` (turn budget burned on dead tools) is a known failure mode of LLM-family coding
  seats that a new always-reasoning model would be exposed to.
