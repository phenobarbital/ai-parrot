---
id: FEAT-964
title: Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat, qualified by a blind 4-way coding benchmark
slug: amazon-ergo-code-seat
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-04
  summary_oneline: Add Amazon Ergo as a coding model and sdd-coder code seat; Bedrock enum + live test first, then a 4-way coding benchmark judged by a thinking model
overall_confidence: medium
base_branch: dev
projects: [ai-parrot, ai-parrot-client-amazon]
tags: [amazon-ergo, bedrock, sdd-coder, dev-loop, code-seat, benchmark]
research_state: sdd/state/FEAT-964/
created: 2026-12-04
updated: 2026-12-04
---

# FEAT-964 — Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat

> **Mode**: enrichment
> **Confidence**: medium
> **Source**: `inline`
> **Audit**: [`sdd/state/FEAT-964/`](../state/FEAT-964/)

---

## 0. Origin

The original request, preserved verbatim. The full source, with the pre-research notes and the model
card facts, is at `sdd/state/FEAT-964/source.md`.

> Incorporar a Amazon Fargo como modelo coding y code seat de sdd-coder, agregarlo al toolkits
> config y al enum Model de amazon Bedrock, lo primero es incorporarlo al enum y ejecutar una
> prueba end-to-end con credenciales reales (ya están en el env) para probar Amazon Fargo, asumo
> una tarea de 4 niveles:
> - solicitar un código del que ya tenemos plena conciencia que funciona a Amazon Fargo
> - solicitarlo a otro modelo de los que están en el code seats de sdd-coder
> - gemini agy con gemini 4 hydrogen
> - un modelo thinking como Fable evalua los 4 (codigo existente, generado por fargo y generado
>   por segundo modelo llm y por gemini) para una determinacion de eficiencia en el coding

The requester confirmed on 2026-12-04 that the model is **Amazon Ergo** ("Fargo", and "argo" in the
command's slug, were typos) and supplied its model card: https://huggingface.co/Amazon-FMR/Ergo .

**Initial signals** (extracted, not interpreted):
- Verbs: "incorporar", "agregar", "ejecutar una prueba", "evalúa" → additive, feature-shaped.
- Named entities: Amazon Ergo, sdd-coder code seat, toolkits config, Amazon Bedrock model enum,
  agy + `gemini-4-hydrogen`, a thinking judge (Fable).
- Ordering stated by the requester: enum first, then a live end-to-end test, then the comparison.
- Acceptance criteria provided: no (a four-step evaluation is described instead).

---

## 1. Synthesis Summary

The request is to make Amazon Ergo 1.0 usable as a Bedrock model and as an `sdd-coder` code seat,
starting with the model tables and a real-credential test, and to justify the seat with a comparison
of four implementations of one known-good piece of code. Research found one fact that reshapes the
work: **Ergo is not served on bedrock-mantle**, the only surface the existing `nova` coding seat
talks to, so adding a roster line is not enough. Ergo is served on bedrock-runtime through the
inference profiles `global.amazon.ergo-1.0` / `us.amazon.ergo-1.0`, and a live call showed that it
accepts the exact OpenAI-style tool-calling request the `nova` dispatcher already sends
(`NovaCodeDispatcher._completion_args`). The proposal is therefore: three rows in
`clients/amazon/models.py`, a live test, a per-model endpoint inside the `nova` backend, a one-off
benchmark on a task from `benchmarks/sdd_lsp`, and — only if Ergo passes its deterministic checks —
a plain seat in `_toolkit_templates/sdd-coder.yaml`. Recommended next step: `/sdd-spec FEAT-964`.

---

## 2. Codebase Findings

> All entries are grounded in the findings at `sdd/state/FEAT-964/findings/`. F008 is a live probe
> and F009 is external documentation; neither is a substitute for the tests this feature must add.

### 2.1 Localization

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | `AmazonModel` | 358-402 | public-id enum (a documentation mirror) — gains the Ergo member | F001 |
| 2 | `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | `PUBLIC_TO_BEDROCK` | 95-153 | authoritative public id → Bedrock base id table | F001 |
| 3 | `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | `REQUIRES_REGION_PREFIX` | 74-84 | default inference-profile prefix; Ergo needs `global` | F001, F008, F009 |
| 4 | `packages/ai-parrot/tests/models/test_bedrock_models.py` | — | — | pins enum values and translation; moves with every model addition | F001 |
| 5 | `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | `CONVERSE_MODELS` | 194-233 | real-credential probe list for Converse — home of the first live Ergo test | F005 |
| 6 | `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | `MANTLE_MODELS` | 243-265 | real-credential probe list for Mantle — Ergo does not belong here | F005, F008 |
| 7 | `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | `NovaCodeDispatcher._create_mantle_client` | 66-142 | builds the OpenAI-compatible client of the `nova` seat; model id passed through unvalidated | F002 |
| 8 | `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | `NovaCodeDispatcher._resolve_mantle_base_url` | 160-174 | resolves ONE process-wide base URL for every nova seat | F008 |
| 9 | `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | `NovaCodeDispatcher._completion_args` | 176-200 | request shape (tools, tool_choice, parallel_tool_calls, max_tokens, optional temperature) | F002, F008 |
| 10 | `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py` | `NovaCodeDispatchProfile` | 93-127 | seat profile: `max_tokens` default 4096, cap 32768 | F002, F009 |
| 11 | `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py` | `DevAgentBackend` | 430-432 | closed Literal of seat backends (unchanged by this proposal) | F003 |
| 12 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | `RosterSeat` | 158-186 | seat schema; has no endpoint field | F003 |
| 13 | `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | `_KEY_RULES` | 20-24 | static credential probe per backend | F003 |
| 14 | `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | `roster` | 24-54 | the shipped "toolkits config" — gains the Ergo seat | F004 |
| 15 | `examples/sdd-coder-mcp.yaml` | `roster` | 63-88 | second tracked copy of the roster, already drifted | F004 |
| 16 | `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | `Seat configuration` | 140-142 | human seat table, already stale (4 listed, 8 shipped) | F004 |
| 17 | `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json` | `models` | 7-24 | price table for Bedrock seats — no Ergo row | F004 |
| 18 | `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | `BACKENDS (nova entry)` | 339-358 | console pick-list of nova models, append-only | F004, F001 |
| 19 | `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | `JUDGE_BACKENDS` | 39-45 | who may judge: `claude-code`, `codex`, `mantle` | F006 |
| 20 | `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | `GoogleCodingDispatcher` | 540-545 | passes `--model <id>` to `agy` — the `gemini-4-hydrogen` arm | F006 |
| 21 | `benchmarks/sdd_lsp/runner.py` | `run_pilot` | 1-40 | nearest reusable harness and source of the benchmark task | F006 |

### 2.2 Constraints Discovered

- **Ergo is not on bedrock-mantle.** The model listing of `bedrock-mantle` in us-east-1 (63 models)
  and us-west-2 (49 models) contains no `ergo` id and no `amazon.*` id. The control plane lists
  `amazon.ergo-1.0` as ACTIVE with inference type `INFERENCE_PROFILE` only, plus the profiles
  `us.amazon.ergo-1.0` and `global.amazon.ergo-1.0`.
  *Implication*: `{backend: nova, model: …ergo…}` as pure config would be sent to Mantle and fail.
  *Evidence*: F008, F009

- **One base URL for all nova seats.** The dispatcher reads a single process-wide setting
  (`DEV_LOOP_NOVA_MANTLE_BASE_URL` / `_REGION`).
  *Implication*: repointing it would move every other nova seat off the surface that serves it; the
  endpoint must be chosen per model.
  *Evidence*: F002, F008

- **The existing wire protocol works.** One call to
  `https://bedrock-runtime.us-east-1.amazonaws.com/openai/v1/chat/completions` with
  `global.amazon.ergo-1.0`, the configured `AWS_NOVA_API_KEY` as bearer, and the dispatcher's argument
  shape returned HTTP 200 in 2.0 s with one well-formed tool call (120 prompt / 108 completion tokens,
  81 of them reasoning).
  *Implication*: no Converse tool loop is needed; the `LLMCodeDispatcher` loop is reusable.
  *Evidence*: F008

- **Temperature must be 1.** `temperature: 0.2` returned HTTP 400: "This model accepts 'temperature'
  only with the value 1."
  *Implication*: the Ergo route must not forward any other temperature.
  *Evidence*: F008

- **Reasoning eats the output budget.** Ergo always reasons; AWS advises at least 8,192 output tokens
  and documents an empty answer with stop reason `max_tokens` as the symptom of too few. The nova
  profile defaults to 4096.
  *Implication*: the Ergo seat needs a higher floor.
  *Evidence*: F002, F009

- **The enum is a mirror.** `translate()` is driven by `PUBLIC_TO_BEDROCK` and
  `REQUIRES_REGION_PREFIX`; `AmazonModel` is documentation.
  *Implication*: "add it to the enum" is three coordinated rows plus the pinned test.
  *Evidence*: F001

- **A wrong id is a SKIP, not a FAIL**, in the live matrix (validation and entitlement errors are
  classified `unavailable`).
  *Implication*: the live Ergo test must assert that the probe ran.
  *Evidence*: F005

- **Gemini / agy never judge.** Both are development-only backends, excluded from `JUDGE_BACKENDS`
  and `PRIMARY_REVIEW_BACKENDS` after agy returned a fabricated review.
  *Implication*: agy may produce a candidate; its output is scored by executed tests, never by its own
  report; the judge is Fable through `claude-code`.
  *Evidence*: F006

- **No comparison harness exists.** Nothing in `benchmarks/`, `scripts/` or the wiki gives one task to
  several models and has a judge compare the results.
  *Implication*: the 4-way comparison is new work; `benchmarks/sdd_lsp` supplies conventions and tasks.
  *Evidence*: F006, F007

- **Three tracked roster copies, one operative file.** The shipped template, `examples/sdd-coder-mcp.yaml`
  and the wiki table disagree already; the roster in force on a seeded machine is the git-ignored
  `.parrot/mcp-toolkits.yaml`.
  *Implication*: shipping the seat does not change an already-seeded machine.
  *Evidence*: F004

- **Strong seats are opt-in.** Complex/unknown tasks run only on seats also listed under
  `complexity.strong_models`.
  *Implication*: Ergo as a plain seat needs no policy change.
  *Evidence*: F003, F004

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched files |
|--------|------|---------|---------------|
| `723eb758bd` | 2026-12-02 | google deprecation models | roster template (gemini seat id), `catalog.py`, google pricing — 35 files |
| `4cc517feca` | 2026-11-30 | feat(anthropic-upgrade): TASK-5751 | **template for a model addition**: one row each in `REQUIRES_REGION_PREFIX`, `PUBLIC_TO_BEDROCK`, `AmazonModel`; plus `catalog.py`, a pricing JSON, `test_bedrock_models.py`, `test_catalog.py`, `test_price_coverage.py`, `token_audit.py` |
| `68fd3c0887` | 2026-10-17 | feat(sdd-coder): replace luna with sol + add opus | roster template only |
| `97f41f0923` | 2026-09-22 | TASK-3583 — ship a second strong MCP seat | roster template + one test in `test_roster.py` |
| `e3b51996d3` | 2026-08-05 | fix(dev-loop): default Nova Converse seats to native Nova models | `dispatchers/nova.py`, `conf.py`, `catalog.py`; records that Nova 2 Lite has no in-region access and needs `us.` |

The nova dispatcher has not changed since 2026-09-05. No commit has ever updated
`examples/sdd-coder-mcp.yaml` or the wiki seat table together with the template. *Evidence*: F001, F002, F004

---

## 3. Probable Scope

Order follows the request: tables → live test → route → benchmark → seat.

### What's New

- **Ergo rows in the Amazon model tables** — public id, base id `amazon.ergo-1.0`, default prefix
  `global`, with the pinned unit test.
  *If not built*: the request's first step is unmet and `BedrockConverseClient` cannot resolve a public
  Ergo id.
- **Live Ergo test with real credentials** — Converse through the public id, and one tool-calling
  round on the OpenAI-compatible bedrock-runtime route, asserting the probe ran rather than skipped.
  *If not built*: the requested end-to-end test does not exist; the only evidence stays the one-off
  probe in F008.
- **Per-model endpoint inside the `nova` backend** — Ergo goes to
  `bedrock-runtime.<region>.amazonaws.com/openai/v1`, every other nova model stays on Mantle;
  temperature omitted and an output floor of 8,192 for Ergo.
  *If not built*: Ergo cannot be a code seat at all.
- **One-off 4-way coding comparison** — one task from `benchmarks/sdd_lsp`; candidates: the existing
  reference code, Ergo, codex `gpt-5.6-luna`, agy with `gemini-4-hydrogen`. Deterministic scoring first
  (task check, lint, turns, tokens, cost, wall time), then a provenance-blind verdict from Fable.
  A script and a committed report under `benchmarks/`.
  *If not built*: the requested 4-level evaluation and its verdict on coding efficiency do not exist.
- **Ergo seat in the shipped roster** — a plain seat, added only if Ergo's code passes the benchmark's
  deterministic checks; with its price row and console catalog entry.
  *If not built*: the "code seat de sdd-coder" and "agregarlo al toolkits config" parts are unmet.

### What Changes

- **`packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`** — three rows. *Evidence*: F001
- **`packages/ai-parrot/tests/models/test_bedrock_models.py`** — pin the member and its translation to
  `global.amazon.ergo-1.0`. *Evidence*: F001
- **`packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`** — Ergo in the Converse list; a
  bedrock-runtime OpenAI-compatible probe with a tool call. *Evidence*: F005, F008
- **`packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`** — endpoint selection per
  model and Ergo-safe completion args. *Evidence*: F002, F008
- **`packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`** — output-token handling for Ergo.
  *Evidence*: F002
- **`packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`** — the seat line and the
  credential comment. *Evidence*: F004
- **`examples/sdd-coder-mcp.yaml`** and **`wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`** — the
  same seat. *Evidence*: F004
- **`packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json`** — Ergo price row
  ($1.00 in / $3.00 out per 1M tokens on the global profile). *Evidence*: F004, F009
- **`packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`** — Ergo id in the nova model list.
  *Evidence*: F004, F001

### What's Untouched (Non-Goals)

- The existing Mantle seats and the meaning of `DEV_LOOP_NOVA_MANTLE_BASE_URL`.
- The agy reviewer ban and `JUDGE_BACKENDS`.
- `packages/ai-parrot/src/parrot/clients/base.py`.
- The operator-local, git-ignored `.parrot/mcp-toolkits.yaml` (the operator adds the seat there by hand).
- The pre-existing mismatch where the roster probe accepts `BEDROCK_MANTLE_API_KEY` but the nova
  dispatcher reads only `AWS_NOVA_API_KEY`.
- Bringing the three roster copies back in sync beyond adding the Ergo seat.
- Deferred: a reusable seat-qualification benchmark (many tasks, manifest-driven) — a second model
  needing the same comparison, or a decision to gate every new seat on it.
- Deferred: Ergo through the Responses API or a Converse-native tool loop — a capability Chat
  Completions does not expose becoming necessary.
- Deferred: per-seat `reasoning_effort` on the Ergo route — benchmark evidence that it changes quality
  or cost; AWS says it is adjustable (low…max), the Hugging Face card says it is fixed.
- Deferred: Ergo as a strong seat — the benchmark plus real sdd-coder telemetry on complex tasks.
- Deferred: Ergo via the Codex CLI Bedrock provider, OpenRouter or self-hosted weights — the direct
  route proving inadequate.
- Deferred: cached-input pricing for Bedrock seats — Ergo cost reports being materially wrong without it.

### Patterns to Follow

- Model addition as in commit `4cc517feca`: table rows, catalog, pricing and pinned tests in one
  change. *Evidence*: F001
- Seat addition as a template edit. *Evidence*: F004
- Billable tests behind the `real_llm` marker and `PARROT_TEST_REAL_LLM=1`, one list per surface.
  *Evidence*: F005
- Benchmark conventions of `benchmarks/sdd_lsp`: tasks fixed before measurement, identical checks
  across arms, offline by default with an explicit `--live`, a missing trace never counted as zero
  cost. *Evidence*: F006
- Live probe → committed evidence, as in the strict-qualification registry. *Evidence*: F007

### Integration Risks

- **Breaking the other nova seats** by routing through the shared base URL: select per model and test
  a Mantle id and the Ergo id side by side. *Evidence*: F008, F004
- **Empty answers** when reasoning consumes a small `max_tokens`: floor of 8,192; an empty answer that
  stopped on length is a failed attempt, not output. *Evidence*: F009, F002
- **HTTP 400 on temperature**: omit it on the Ergo route and unit-test the arguments. *Evidence*: F008
- **Silent SKIP** on a wrong id in the live matrix: assert not-skipped when credentials are present.
  *Evidence*: F005
- **Judge bias and unverified agy claims**: strip provenance and shuffle candidates before judging;
  executed checks come before any LLM verdict. *Evidence*: F006
- **One task is thin evidence**: the report states the limit; the result is a go/no-go for a plain
  seat, not a ranking of models. *Evidence*: F006, F007
- **Quota reservation**: each request reserves its full output limit against the account quota, so
  the seat's `max_tokens` stays near need, not at the 131,072 ceiling. *Evidence*: F009

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | Adding Ergo to the Amazon model tables is three rows in `models.py` plus the pinned test | F001 | high | tables and the latest model-addition commit read directly |
| C2 | The invocable ids are `global.amazon.ergo-1.0` and `us.amazon.ergo-1.0`; the base id cannot be called in-region | F008, F009 | high | control-plane listing on this account agrees with the AWS model card; one successful call with the global id |
| C3 | Ergo is not available on bedrock-mantle for this account | F008 | high | listing of two regions; other regions not listed |
| C4 | The existing nova seat cannot run Ergo without a code change | F002, F008 | high | one process-wide Mantle base URL; Ergo is not on that surface |
| C5 | Ergo works with the repository's OpenAI-style tool loop on bedrock-runtime using the Bedrock key already configured | F008, F009 | medium | one single-turn call with one tool; multi-turn tool results, streaming and a real task not exercised; the probe used raw HTTP, not `BedrockMantleClient` |
| C6 | Ergo rejects any temperature other than 1 | F008 | high | explicit HTTP 400 from the service |
| C7 | The nova profile's default `max_tokens` (4096) is too low for Ergo | F002, F009 | medium | AWS guidance; not reproduced — the probe ran at 8192 on a trivial task |
| C8 | A roster seat is pure config; one on an existing backend needs no Python change | F003, F004 | high | seat schema, probe and template-only seat commits |
| C9 | No existing harness can run the 4-way comparison | F006, F007 | medium | absence from a grep and lexical wiki search; `benchmarks/sdd_lsp` read only at its head |
| C10 | agy may generate a candidate with `gemini-4-hydrogen` but must not judge | F006 | high | dispatcher, catalog and the explicit ban in code |
| C11 | The installed agy accepts `--model gemini-4-hydrogen` on this account | F006 | low | not run; the catalog entry is a pick-list |
| C12 | Adding the seat to the template breaks no existing test | F004 | medium | the one test known to read it only needs two strong MCP seats; eight other files that reference the template were not read |
| C13 | A missing Ergo price row would fail the price-coverage test once the seat ships | F001, F004 | low | the test pins roster ids to price rows, but was only grepped |

Distribution: **7** high, **4** medium, **2** low.

The low claims do not carry the conclusion: C11 is settled by the first benchmark run, C13 by reading
one test. Overall confidence is medium because C5 — the claim the seat depends on — rests on a single
call.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **Which model is "Amazon Fargo"?** — *Resolved*: "es Amazon Ergo"; model card
  https://huggingface.co/Amazon-FMR/Ergo.
  *Resolves claims*: C2
- [x] **U1 — How should the Ergo seat reach bedrock-runtime?** — *Resolved*: inside the `nova`
  backend; the dispatcher selects the endpoint per model and the seat stays
  `backend: nova, model: global.amazon.ergo-1.0`.
  *Resolves claims*: C4, C5
- [x] **U2 — Which known-good code is the benchmark task?** — *Resolved*: a task from
  `benchmarks/sdd_lsp`; `/sdd-spec` reads the twelve and proposes one for the requester to confirm.
  *Resolves claims*: C9
- [x] **U3 — Which model is the second LLM candidate?** — *Resolved*: a model that is in the roster,
  `gpt-5.6-luna` on the `codex` backend ("si no es gpt-5.5 uno que esté en el roster, como
  GPT-5.6-luna"; the first answer, "codex gpt-5.5 (creo que codex-spark está siendo deprecated)", was
  withdrawn because `gpt-5.5` is not a roster seat). `gpt-5.6-luna` is a seat — and a strong model —
  in the operator-local `.parrot/mcp-toolkits.yaml`; the shipped template replaced it with
  `gpt-5.6-sol` in commit `68fd3c0887`. The comparison therefore sets Ergo against a strong seat run
  by the Codex harness, not against a peer on the same tool loop — the report must say so.
  *Resolves claims*: C9
  *Evidence*: F004
- [x] **U4 — Does the seat ship regardless of the benchmark, and as what?** — *Resolved*: a plain seat,
  only if Ergo's code passes the benchmark's deterministic checks.
  *Resolves claims*: C8
- [x] **U5 — One-off run or reusable harness?** — *Resolved*: one-off; a script and a committed report.
  *Resolves claims*: C9

### Unresolved (defer to spec / implementation)

- [ ] **Which of the twelve `sdd_lsp` tasks is the benchmark task?** — *Owner*: `/sdd-spec` proposes,
  requester confirms.
  *Blocks claims*: C9
  *Plausible answers*: a task with an existing reference implementation, a deterministic check and
  medium size.
- [ ] **Is `gpt-5.3-codex-spark` being deprecated?** — *Owner*: requester.
  *Blocks claims*: none in this feature (the roster's `codex-spark` seat is out of scope).
  *Plausible answers*: a) yes — open a separate fix for the seat · b) no — nothing to do.
  The repository holds no deprecation marker for it.

Research-answerable follow-ups for `/sdd-spec` (not questions for the requester): where
`NovaCodeDispatchProfile.temperature` is defined and its default; how
`test_bundled_tables_price_the_published_roster_models` maps roster ids to price rows; whether the
eight other files that reference the template path pin seat counts; whether `BedrockMantleClient` can
serve bedrock-runtime by `base_url` alone; a Converse probe and a `us.amazon.ergo-1.0` probe;
`benchmarks/sdd_lsp/seats/bedrock_mantle_seat.py` as reusable seat code.

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-964`** — *Rationale*: localization is verified and the one architectural fork (how
the seat reaches bedrock-runtime) was settled in §5; what remains is contract-level detail.

### Alternatives

- **`/sdd-brainstorm FEAT-964`** — if the per-model endpoint inside `nova` should be weighed again
  against a dedicated backend or the Codex CLI route.
- **`/sdd-task FEAT-964`** — not suitable: five work items across two packages and a benchmark.
- **Manual review** — not needed: research was not truncated.

---

## 7. Research Audit

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-964/state.json` |
| Source (raw) | `sdd/state/FEAT-964/source.md` |
| Research plan | `sdd/state/FEAT-964/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-964/findings/F001-*.md` … `F009-*.md` |
| Lane originals | `sdd/state/FEAT-964/findings/.audit/` (17 files) |
| Synthesis (JSON) | `sdd/state/FEAT-964/synthesis.json` |

**Budget consumed**:
- Files read: 22 / 40
- Grep calls: 24 / 25
- Git calls: 10 / 10
- Wall time: 668 s / 300 s (three parallel lanes; the read hook forced ranged reads)
- Truncated: **no** — one planned query skipped (`bedrock.py`, 2,361 lines), one partly executed
  (`dispatchers/mantle.py`)

**Outside the plan**: two follow-ups by the parent — a catalog listing plus two inference calls
against Bedrock with the configured credentials (F008, well under one cent), and the AWS / Hugging
Face documentation (F009). Citation check: 71 citations checked inline; one path named by a commit's
file list (`docs/dev_loop/nova-backend.md`) no longer exists and is flagged in F002.

**Mode determination**: `auto` → resolved to `enrichment` (additive verbs: "incorporar", "agregar").

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Fable 5.2), for Jesus Lara |
