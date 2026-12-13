---
id: F004
query_id: Q010, Q018, Q020, Q004, Q006
type: grep + git_log + wiki_related + wiki_page
intent: "Every place the shipped nova seat model ID is hard-coded (templates, examples, tests, docs) — the blast radius of adding a seat."
executed_at: 2026-12-04T11:43:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-004, FC-007, FG-002, FW-004, FW-005]
---

# F004 — Roster config copies, per-model tables outside the enum, template consumers and history

## Summary

**[FC-004]** Tracked copies of the sdd-coder roster: (1) the shipped seed template
`_toolkit_templates/sdd-coder.yaml` (8 seats, 4 strong models); (2) `examples/sdd-coder-mcp.yaml`
(6 seats, already drifted: `gemini-3.5-flash`, `sonnet-5`, no `gpt-5.6-sol`/`opus`); (3) the seat table in
`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`. The roster actually in force on this machine is the
git-ignored `.parrot/mcp-toolkits.yaml`, which already carries six `nova` seats (glm, kimi, mistral, qwen,
minimax, glm5) and differs from the template. One test reads the shipped template:
`test_shipped_template_has_two_retry_capable_strong_seats` (asserts ≥2 non-native strong seats — adding a
seat cannot break it). Mantle pricing for nova seats is a separate table, `aws.bedrock.json`, keyed by the
Mantle model id; it has no Ergo row.

**[FC-007]** Four model-keyed tables exist outside `models.py`. (1) `MODEL_WINDOWS` in memory compaction — prefix-keyed
context windows; has no `amazon.`/`nova`/`qwen`/`ergo` prefix at all, so Bedrock non-Claude models already
fall to the default window. (2) `aws.bedrock.json` pricing — keyed by Mantle id, four rows, no Ergo.
(3) `MODEL_MAX_OUTPUT_TOKENS` in dev_loop `models/nova.py` — output clamp, optional. (4) `catalog.py`
`BACKENDS` nova `models=` — console pick-list, "append-only". `conf.py` holds nova default-model settings
(`DEV_LOOP_NOVA_*`) but no per-model table. Nothing in these tables validates a seat's model id; they only
affect budgeting, cost reporting and UI.

**[FG-002]** 7 commits since the template was created on 2026-09-13 (TASK-3211). Seat changes are small and
mostly touch ONLY the template: `68fd3c0887` (luna → sol, + opus) changed no other file;
`97f41f0923` (second strong MCP seat) added the seat in both `roster` and
`complexity.strong_models` plus one regression test in `test_roster.py`. No commit in this history
co-changed `examples/sdd-coder-mcp.yaml` or any doc with the template.

**[FW-004]** `wikitoolkit related` on the template returns only its parent directory (`contains`) — the graph
holds no `references` edges for the yaml. Consumers surfaced by the queries instead: the
installer's `_roster_report` loads the `sdd-coder` section through `load_toolkits_config`, probes
it statically and warns when fewer than two strong MCP seats are available; `test_roster.py`
pins the shipped template (two retry-capable strong seats); `examples/sdd-coder-mcp.yaml` is a
second copy of the config.

**[FW-005]** `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` is the human doc for seats: an Install
section naming per-seat credentials and a "Seat configuration" table. The table lists only 4
seats and shows `gemini-3.5-flash`, while the shipped template has 8 seats and
`gemini-3.6-flash` — the doc is already stale and must be touched when a seat is added. It
states the invariant "no model id, backend, or provider key appears in Python or in the
sdd-worker/sdd-coder prompts". It also documents the feedback loop (`coder_record_feedback`,
`coder_feedback_report`, `feedback.enabled: false` for a baseline) and model suspension
(`coder_suspend_model`).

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
  cited_by: FC-004, FG-002, FW-004

- path: `examples/sdd-coder-mcp.yaml`
  lines: 63-88
  symbol: `roster`
  excerpt: |
    64         - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}
    65         - {label: gemini,      kind: mcp,    backend: google-compat, model: gemini-3.5-flash}
    66         - {label: codex-spark, kind: mcp,    backend: codex,         model: gpt-5.3-codex-spark}
    67         - {label: gpt-5.6-terra, kind: mcp,  backend: codex,         model: gpt-5.6-terra}
    68         - {label: sonnet-5,    kind: native, model: sonnet-5}
  cited_by: FC-004

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 140-142
  symbol: `Seat configuration`
  excerpt: |
    140 | `qwen` | mcp | `nova` | `qwen.qwen3-coder-480b-a35b-instruct` | — |
    142 | `codex-spark` | mcp | `codex` | `gpt-5.3-codex-spark` | `gpt-5.3-codex` |
  cited_by: FC-004, FW-005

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
  cited_by: FC-004

- path: `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py`
  lines: 443-462
  symbol: `test_shipped_template_has_two_retry_capable_strong_seats`
  excerpt: |
    450     template_path = files("parrot.mcp") / "_toolkit_templates" / "sdd-coder.yaml"
    453     seats = [RosterSeat(**seat) for seat in kwargs["roster"]]
    459     strong_seats = eligible_seats(_assessment("complex"), seats, policy)
    460     retry_capable = [seat for seat in strong_seats if seat.kind != "native"]
    462     assert len(retry_capable) >= 2, f"expected >=2 non-native strong seats, got {[s.label for s in retry_capable]}"
  cited_by: FC-004, FG-002, FW-004

- path: `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json`
  lines: 1-25
  symbol: `models`
  excerpt: |
    12     "minimax.minimax-m2.5": {
    13       "input_per_1m": 0.3,
    14       "output_per_1m": 1.2
    20     "qwen.qwen3-coder-480b-a35b-instruct": {
    21       "input_per_1m": 0.45,
    22       "output_per_1m": 1.8
  cited_by: FC-004, FC-007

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
  cited_by: FC-004, FC-007

- path: `packages/ai-parrot/src/parrot/memory/compaction/budget.py`
  lines: 43-64
  symbol: `MODEL_WINDOWS`
  excerpt: |
    43 MODEL_WINDOWS: Dict[str, int] = {
    44     "claude-": 200_000,
    45     "claude-fable-": 1_000_000,
    55     "gpt-4o": 128_000,
    60     "gemini-": 1_048_576,
    63     "mistral-large": 128_000,
  cited_by: FC-007

- path: `packages/ai-parrot/src/parrot/conf.py`
  lines: 514-520
  symbol: `AWS_NOVA_API_KEY`
  excerpt: |
    514 AWS_NOVA_API_KEY = config.get("AWS_NOVA_API_KEY", fallback=None)
    516 # BEDROCK_MANTLE_API_KEY — dedicated bearer key for BedrockMantleClient;
    517 #   falls back to AWS_NOVA_API_KEY above when unset (see mantle.py).
    520 BEDROCK_MANTLE_API_KEY = config.get("BEDROCK_MANTLE_API_KEY", fallback=None)
  cited_by: FC-007

- path: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`
  lines: 49-54
  symbol: `complexity.strong_models`
  excerpt: |
    commit 68fd3c0887
    -          - {canonical_model: gpt-5.6-luna, backend: codex, model: gpt-5.6-luna}
    +          - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
    +          - {canonical_model: opus-4, backend: native, model: opus}
  cited_by: FG-002

- path: `packages/ai-parrot/src/parrot/sdd/installer.py`
  lines: 1925-1970
  symbol: `_roster_report`
  wiki: `sym:packages/ai-parrot/src/parrot/sdd/installer.py#_roster_report` (score 1.00)
  excerpt: |
    section = load_toolkits_config(root).toolkits.get("sdd-coder")
    roster = RosterConfig(seats=kwargs["roster"])
    results = asyncio.run(RosterProbe(smoke=None).probe(roster))
    strong = {(m.backend, m.model) for m in roster.complexity.strong_models}
    if len(strong_mcp) < 2:
        lines.append("warning: fewer than two strong MCP seats are available ...
  cited_by: FW-004

- path: `examples/sdd-coder-mcp.yaml`
  lines: n/a
  symbol: `sdd-coder`
  wiki: `file:examples/sdd-coder-mcp.yaml` (score 0.71-0.92)
  excerpt: |
    # FEAT-549 — sdd-coder orchestration kernel as a local MCP toolkit.
  cited_by: FW-004

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: n/a (section "Install")
  symbol: `Install`
  excerpt: |
    - `nova` (Qwen3-Coder on Bedrock Mantle): `BEDROCK_MANTLE_API_KEY` or ...
      `env/.env`, the seat is dropped as unavailable.
  cited_by: FW-005

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: n/a (section "Per-delivery correction feedback")
  symbol: `coder_feedback_report`
  excerpt: |
    `coder_feedback_report` reports correction commits per reviewed task by ...
    `feedback.enabled: false` supports collecting a baseline while still recording ...
    the report alone does not prove feedback caused an improvement.
  cited_by: FW-005

<!-- FG-002 -->
Per-commit entries:

| SHA | Date | Message | Files |
|---|---|---|---|
| 723eb758bd | 2026-12-02 | google deprecation models | template +1/-1 among 35 files (gemini seat model ID bump; also `flows/dev_loop/catalog.py`, `flows/dev_loop/models/google_compat.py`, `observability/cost/pricing/google.json`) |
| 4920dd9ef8 | 2026-10-28 | fix(sdd-coder): apply RosterSeat.effort to native seats | template +4/-2 |
| 21b5d3e26d | 2026-10-27 | feat(sdd-coder): HOTFIX-sdd-coder-seat-effort-2 — resolve and apply per-seat effort | template +10 |
| 68fd3c0887 | 2026-10-17 | feat(sdd-coder): replace luna with sol + add opus to strong seat roster | template only |
| 97f41f0923 | 2026-09-22 | TASK-3583 — ship a second strong MCP seat | template + test_roster.py |
| 3b28f396ed | 2026-09-17 | fix(sdd-coder): ship FEAT-561 strong-model allowlist in the packaged roster template | template +19/-1 |
| 32fc04920f | 2026-09-13 | TASK-3211 — Packaged toolkit templates + .parrot/mcp-toolkits.yaml seeder | template created (+16) |

## Notes

<!-- from FC-004 -->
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

<!-- from FC-007 -->
- Ergo facts from the model card that would populate these: context 1,048,576; max output 131,072;
  $1 / $0.03 cached / $3 per MTok.
- The pricing JSON has no cached-input field in its existing rows (`input_per_1m`, `output_per_1m` only);
  whether the loader supports a cached rate was not checked.
- The shape of the cost loader and any test pinning `aws.bedrock.json` rows were not read (budget).
- `benchmarks/tool_optimizations/prices.yaml` is another price list (bedrock-converse keyed), used only by
  that benchmark.

<!-- from FG-002 -->
- A seat becomes eligible for complex/unknown tasks only by ALSO being listed under
  `complexity.strong_models` (both precedents edit both blocks). Whether Ergo ships as a plain
  seat or a strong seat is a design decision the history does not make for us.
- The template is seeded into a per-machine `.parrot/mcp-toolkits.yaml` (TASK-3211 title); an
  already-seeded machine would not pick up a template change by itself.
  [cross-lane: type=grep, intent=find the seeder for .parrot/mcp-toolkits.yaml and whether it re-syncs an existing file when the packaged template changes]
- Two commits (4920dd9ef8, 21b5d3e26d) added the per-seat `effort` comment block, which states
  the nova backend ignores `effort` with a WARNING — consistent with Ergo's "fixed reasoning
  effort" on its model card.

<!-- from FW-004 -->
- Whether Ergo should also be a `complexity.strong_models` entry (eligible for complex/unknown
  tasks) is a policy decision the wiki cannot answer; the benchmark is the natural evidence.
- [cross-lane: type=grep, intent=other tests/docs that assert the template's seat list or count (labels qwen/gemini/codex-spark)]

<!-- from FW-005 -->
- `coder_feedback_report` is production telemetry (correction commits per model), not a
  controlled same-task comparison — it can track Ergo AFTER it becomes a seat, it does not
  replace the requested 4-way benchmark.
