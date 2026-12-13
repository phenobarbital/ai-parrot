---
id: FC-004
query_id: Q010
type: grep
intent: "Every place the shipped nova seat model ID is hard-coded (templates, examples, tests, docs) — the blast radius of adding a seat."
executed_at: 2026-12-04T11:43:00Z
duration_ms: 0
parent_id: null
depth: 0
---

# FC-004 — The roster lives in three tracked copies plus one git-ignored operative file; only one test pins the shipped template

## Summary

Tracked copies of the sdd-coder roster: (1) the shipped seed template
`_toolkit_templates/sdd-coder.yaml` (8 seats, 4 strong models); (2) `examples/sdd-coder-mcp.yaml`
(6 seats, already drifted: `gemini-3.5-flash`, `sonnet-5`, no `gpt-5.6-sol`/`opus`); (3) the seat table in
`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`. The roster actually in force on this machine is the
git-ignored `.parrot/mcp-toolkits.yaml`, which already carries six `nova` seats (glm, kimi, mistral, qwen,
minimax, glm5) and differs from the template. One test reads the shipped template:
`test_shipped_template_has_two_retry_capable_strong_seats` (asserts ≥2 non-native strong seats — adding a
seat cannot break it). Mantle pricing for nova seats is a separate table, `aws.bedrock.json`, keyed by the
Mantle model id; it has no Ergo row.

## Citations

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`
  lines: 24-54
  symbol: `roster`
  excerpt: |
    25         - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}
    26         - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.6-flash}
    27         - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
    28         - {label: haiku,       kind: native, model: haiku}
    34         - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
    51           - {canonical_model: gpt-5.6-terra, backend: codex, model: gpt-5.6-terra}

- path: `examples/sdd-coder-mcp.yaml`
  lines: 63-88
  symbol: `roster`
  excerpt: |
    64         - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}
    65         - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.5-flash}
    66         - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
    67         - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
    68         - {label: sonnet-5,    kind: native, model: sonnet-5}

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 140-142
  symbol: `seat table`
  excerpt: |
    140 | `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |
    142 | `codex-spark` | mcp | `codex` | `gpt-5.3-codex-spark` | `gpt-5.3-codex` |

- path: `.parrot/mcp-toolkits.yaml`
  lines: 85-103
  symbol: `roster (git-ignored, operator-local)`
  excerpt: |
    85         - {label: glm,         kind: mcp,    backend: nova,          model: zai.glm-4.7-flash}
    86         - {label: kimi,        kind: mcp,    backend: nova,          model: moonshotai.kimi-k2.5}
    87         - {label: mistral,     kind: mcp,    backend: nova,          model: mistral.devstral-2-123b}
    88         - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}
    89         - {label: minimax,     kind: mcp,    backend: nova,          model: minimax.minimax-m2.5}
    90         - {label: glm5,        kind: mcp,    backend: nova,          model: zai.glm-5}

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py`
  lines: 443-462
  symbol: `test_shipped_template_has_two_retry_capable_strong_seats`
  excerpt: |
    450     template_path = files("parrot.mcp") / "_toolkit_templates" / "sdd-coder.yaml"
    453     seats = [RosterSeat(**seat) for seat in kwargs["roster"]]
    459     strong_seats = eligible_seats(_assessment("complex"), seats, policy)
    460     retry_capable = [seat for seat in strong_seats if seat.kind != "native"]
    462     assert len(retry_capable) >= 2, f"expected >=2 non-native strong seats, got {[s.label for s in retry_capable]}"

- path: `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json`
  lines: 7-24
  symbol: `models`
  excerpt: |
    12     "minimax.minimax-m2.5": {
    13       "input_per_1m": 0.3,
    14       "output_per_1m": 1.2
    20     "qwen.qwen3-coder-480b-a35b-instruct": {
    21       "input_per_1m": 0.45,
    22       "output_per_1m": 1.8

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 339-358
  symbol: `BACKENDS (nova entry)`
  excerpt: |
    340         id="nova",
    343         model_env="DEV_LOOP_NOVA_CODE_MODEL",
    344         default_model="minimax.minimax-m2.5",
    345         models=(
    346             "minimax.minimax-m2.5",
    357             "qwen.qwen3-coder-480b-a35b-v1:0",
    358             "gpt-5.6-sol",

## Notes

- Other files that reference the template path (not read; from a path grep): `parrot/mcp/toolkit_seed.py`,
  `parrot/knowledge/wiki/claude_code/installer.py`, `tests/flows/dev_loop/sdd_coder/test_toolkit.py`,
  `test_mcp_local.py`, `test_engine_dispatch.py`, `test_complexity_routing.py`,
  `tests/mcp/test_toolkit_seed_install_metadata.py`, `scripts/install/install-parrot.{sh,ps1}`. Whether any
  of them pins seat count/labels was NOT verified in this lane.
- "Toolkits config" in the request is ambiguous between the shipped template and the local
  `.parrot/mcp-toolkits.yaml`; only the former is committable. The dev-loop console catalog
  (`catalog.py` nova `models=`) is a fourth, separate list of selectable nova models.
- Pricing on the Ergo model card: $1 / MTok input, $0.03 cached input, $3 / MTok output (Bedrock).
- The qwen seat id differs per surface: `…-instruct` on Mantle vs `…-v1:0` on bedrock-runtime — precedent
  that the Ergo Mantle id may not equal the Converse id.
