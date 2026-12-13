---
id: FW-005
query_id: Q006
type: wiki_page
intent: "Prior coding-model benchmark or seat-qualification work to reuse for the 4-way comparison."
executed_at: 2026-12-04T11:40:00Z
duration_ms: 0
parent_id: FW-006
depth: 1
---

# FW-005 — Orchestrator wiki page lists seats (already drifted from the template)

## Summary

`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` is the human doc for seats: an Install
section naming per-seat credentials and a "Seat configuration" table. The table lists only 4
seats and shows `gemini-3.5-flash`, while the shipped template has 8 seats and
`gemini-3.6-flash` — the doc is already stale and must be touched when a seat is added. It
states the invariant "no model id, backend, or provider key appears in Python or in the
sdd-worker/sdd-coder prompts". It also documents the feedback loop (`coder_record_feedback`,
`coder_feedback_report`, `feedback.enabled: false` for a baseline) and model suspension
(`coder_suspend_model`).

## Citations

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: n/a (section "Seat configuration")
  symbol: `Seat configuration`
  wiki: `file:wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` (score 1.00)
  excerpt: |
    The roster is pure configuration (`kwargs.roster` in the yaml) — no model
    id, backend, or provider key appears in Python or in either the prompts:
    | `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |
    | `gemini` | mcp | `google-compat` | `gemini-3.5-flash` | — |
    | `codex-spark` | mcp | `codex` | `gpt-5.3-codex-spark` | `gpt-5.3-codex` |
    | `haiku` | native | — | `haiku` | — |

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: n/a (section "Install")
  symbol: `Install`
  excerpt: |
    - `nova` (Qwen3-Coder on Bedrock Mantle): `BEDROCK_MANTLE_API_KEY` or ...
      `env/.env`, the seat is dropped as unavailable.

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: n/a (section "Per-delivery correction feedback")
  symbol: `coder_feedback_report`
  excerpt: |
    `coder_feedback_report` reports correction commits per reviewed task by ...
    `feedback.enabled: false` supports collecting a baseline while still recording ...
    the report alone does not prove feedback caused an improvement.

## Notes

- `coder_feedback_report` is production telemetry (correction commits per model), not a
  controlled same-task comparison — it can track Ergo AFTER it becomes a seat, it does not
  replace the requested 4-way benchmark.
