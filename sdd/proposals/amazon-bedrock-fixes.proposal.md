---
id: FEAT-1015
title: Amazon Bedrock fixes — bounded tool loops, botocore key auth, live Nova E2E
slug: amazon-bedrock-fixes
type: feature
mode: enrichment
status: review
source:
  kind: inline
  jira_key: null
  jira_url: null
  fetched_at: 2026-12-11
  summary_oneline: "Amazon Bedrock fixes (Converse + Mantle): tool-loop round limit, botocore 1.41.5 key auth, promptCaching rejected by Nova, live E2E"
overall_confidence: high
base_branch: dev
projects:
  - ai-parrot
  - ai-parrot-client-amazon
tags:
  - clients
  - bedrock
  - nova
  - mantle
  - tool-loop
  - botocore
research_state: sdd/state/FEAT-1015/
created: 2026-12-11
updated: 2026-12-11
---

# FEAT-1015 — Amazon Bedrock fixes: bounded tool loops, botocore key auth, live Nova E2E

> **Mode**: enrichment
> **Confidence**: high
> **Source**: `inline`
> **Audit**: `sdd/state/FEAT-1015/` — kept local, not tracked in git (owner's request, 2026-12-11)

---

## 0. Origin

> amazon-bedrock-fixes -- He encontrado algunos errores de ejecucion de Amazon Bedrock (y que afectan a
> Mantle/Converse) que deberíamos implementar: uno de ellos es el max_iterations que ya tiene
> GoogleGenAIClient para evitar que un tool call se vaya al infinito "  - q03 (pasos de canje de la promo de
> fiestas): sin caché, Nova entró en un bucle de unas 100 llamadas a pageindex_read_segments con un doc_id
> que no existe en ese árbol y se cortó a los 240 s. Gemini sí se recupera de ese error." - 3. Con un
> botocore nuevo (1.41.5) falla la autenticación por llave: _StaticBedrockTokenProvider.load_token() no
> acepta el argumento signing_name. Se arregla con un cambio de una línea.
> 4. prompt_cache además agrega additionalModelRequestFields.promptCaching, y Nova lo rechaza. Estos cambios
> incluyen un live end-to-end test contra Nova, Nova 2 y Nova Lite para determinar si los cambios son
> consistentes (agente recuperandose de un max_iterations, soporte a nueva version de botocore, no error,
> soporte a prompt_cache y control correcto del tool execution

**Initial signals** (extracted, not interpreted):
- Verbs: "falla", "rechaza", "entró en un bucle" (defects); "implementar", "incluyen un live end-to-end test" (deliverables)
- Named entities: Bedrock Converse, Mantle, Nova / Nova 2 / Nova Lite, `GoogleGenAIClient.max_iterations`,
  `_StaticBedrockTokenProvider.load_token`, `signing_name`, botocore 1.41.5,
  `additionalModelRequestFields.promptCaching`, `pageindex_read_segments`
- Acceptance criteria provided: yes — four live checks (recovery at `max_iterations`, new botocore, prompt cache, tool-execution control)

---

## 1. Synthesis Summary

The request bundles three defects of the Bedrock clients and one live test. Research confirms two of them
and finds the third already fixed on `dev`. `BedrockConverseBase.ask()` and `resume()` loop on `while True`
with no round limit, and `ask_stream()` stops at 25 rounds without giving the model a final turn; Mantle
inherits the same gap from `OpenAIBaseClient.ask()`. `_StaticBedrockTokenProvider.load_token(self)` takes no
keyword, while botocore 1.40.61 and later call `load_token(signing_name=...)`; `uv.lock` already resolves
1.40.61, so the failure is not limited to 1.41.5. The `promptCaching` field was removed from `dev` today by
PR #2357 and is in no release yet, so that item needs live verification, not code. The proposal is one
feature: a `max_iterations` limit (default 15) with a tools-disabled final turn in `BedrockConverseBase` and
`OpenAIBaseClient`, the `load_token` signature fix, and a live E2E over the four text Nova models.

---

## 2. Codebase Findings

### 2.1 Localization

Paths under `A/` are `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/`.

| # | Path | Symbol | Lines | Role | Evidence |
|---|------|--------|-------|------|----------|
| 1 | `A/bedrock.py` | `_StaticBedrockTokenProvider.load_token` | 214-216 (class 195-220; registered at 448) | static bearer-token provider; `load_token(self)` takes no keyword | F001, F002 |
| 2 | `A/bedrock.py` | `BedrockConverseBase.ask` | 1250-1725 | text tool loop, `while True` at 1424; exits only on `stopReason != "tool_use"` or `BudgetExhausted` | F003 |
| 3 | `A/bedrock.py` | `BedrockConverseBase.ask_stream` | 1728-2087 | `_max_tool_rounds = 25` at 1850; at the cap it exits with whatever text was streamed | F003 |
| 4 | `A/bedrock.py` | `BedrockConverseBase.resume` | 2090-2396 | `while True` at 2186, same loop body | F003 |
| 5 | `A/bedrock.py` | `BedrockConverseBase._finalize_budgeted` | 564-667 | the only tools-disabled final attempt today (FEAT-550 token budget) | F003 |
| 6 | `A/bedrock.py` | `BedrockConverseBase._apply_cache_hints`, `supports_prompt_cache` | 947-1032, 144-154 | prompt cache through `cachePoint` only; gated to `anthropic.claude` / `amazon.nova` | F004 |
| 7 | `A/nova/mantle.py` | `BedrockMantleClient` | 36-154 | `OpenAIBaseClient` subclass; overrides only `__init__`; no botocore, no `cachePoint` | F005 |
| 8 | `packages/ai-parrot/src/parrot/clients/openai_base.py` | `OpenAIBaseClient` | 640, 1380-1386 | `ask` loop `while getattr(result, "tool_calls", None)` uncapped; stream loop capped at 25 | F005 |
| 9 | `packages/ai-parrot-client-google/src/parrot/clients/google/client.py` | `GoogleGenAIClient` | 2553, 2616, 3069-3107 | reference: `max_iterations: int = 15` and a tools-disabled synthesis turn at the cap | F006 |
| 10 | `packages/ai-parrot/src/parrot/clients/base.py` | `AbstractClient._execute_tool` | 1834-1895 | tool dispatch; no loop guard on `dev` | F007, F013 |
| 11 | `A/nova/client.py`, `A/models.py` | `NovaClient`, Nova ids | 34; 225-230 | `NovaClient` inherits every text method; ids `nova-pro`, `nova-lite`, `nova-micro`, `nova-2-lite` | F008 |
| 12 | `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | `pytestmark` | 48 | live convention: `real_llm` + `PARROT_TEST_REAL_LLM=1`, skip without credentials | F009 |
| 13 | `pyproject.toml`, `uv.lock` | boto override | 120-127; 4315-4316 | `aioboto3==15.5.0` / `aiobotocore==2.25.1` → botocore 1.40.61 | F002, F014 |

### 2.2 Constraints Discovered

- **FEAT-1013 is in flight on the same ground.** It adds `parrot/clients/tool_loop_guard.py` and edits
  `AbstractClient._execute_tool` and `__init_subclass__`. None of it is on `dev`; the code is on
  `origin/feat-FEAT-1013-google-tool-loop-guards`.
  *Implication*: FEAT-1015 must not edit those two sites, and its limit must be shaped so the guard can be
  plugged in later. *Evidence*: F013, F015
- **FEAT-1013 §8 assigned this work elsewhere.** `sdd/specs/google-tool-loop-guards.spec.md:83` and `:805`
  say the round limit for the non-Google clients would be "an extension of this spec … not a separate spec".
  *Implication*: FEAT-1015 supersedes that for `BedrockConverseBase` and `OpenAIBaseClient` (decision U1, U2);
  the FEAT-1013 spec needs a note, and `AnthropicClient` stays there. *Evidence*: F015
- **One engine, two clients.** `NovaClient` and `BedrockConverseClient` inherit `ask` / `ask_stream` /
  `resume` from `BedrockConverseBase`. *Implication*: one change covers both. *Evidence*: F008
- **`OpenAIBaseClient` is core.** It is the loop of every OpenAI-compatible client and of the dev-loop Nova
  coding seat. *Implication*: the limit is a per-call parameter with a client-level default. *Evidence*: F005
- **The token budget owns final attempts.** `_finalize_budgeted` runs inside the exactly-once reservation
  machinery. *Implication*: the round-limit final turn goes through the same budgeted attempt path.
  *Evidence*: F003
- **The shared `.venv` hides both defects.** It holds botocore 1.35.36, which calls `load_token()` with no
  argument and does not know `cachePoint`; `uv.lock` resolves 1.40.61.
  *Implication*: the live run needs a lock-faithful or overlay environment. *Evidence*: F002
- **Live tests are opt-in.** *Implication*: the new module uses `real_llm` + `PARROT_TEST_REAL_LLM=1` and
  skips without credentials. *Evidence*: F009

### 2.3 Recent History (Relevant)

| Commit | When | Message | Touched |
|--------|------|---------|---------|
| `48a41a0557` (PR #2357) | 2026-12-11 | removes `additionalModelRequestFields.promptCaching`; adds `_apply_cache_hints`, `prompt_cache` on `ask_stream`, `test_bedrock_prompt_cache.py` | `A/bedrock.py`, tests |
| `746219f7d0` | 2026-12-11 | Dependabot remediation | amazon client `pyproject.toml` |
| `d3fa1e275e` | 2026-09-11 | TASK-3142, per-attempt hooks in `OpenAIBaseClient._chat_completion` | last functional Mantle change |
| `537d78acdb` | 2026-07-11 | TASK-1746, introduced `promptCaching` | `A/bedrock.py` |

`48a41a0557` is on `origin/dev`, not on `origin/main`, and in no tag: every release, v3.0.0 included, still
sends `promptCaching` (F004). `bedrock.py` has 13 commits in 60 days; none touches a round limit or the token
provider (F011). No commit on any ref mentions `signing_name` (F012).

---

## 3. Probable Scope

### What's New

- **`max_iterations: int = 15` on `BedrockConverseBase.ask` / `ask_stream` / `resume`**, with a client-level
  default. *If not built*: Nova keeps calling a failing tool until an outer timeout (source item 1).
- **Tools-disabled final turn at the limit (Bedrock Converse)** — when the limit is reached while the model
  still requests tools, one more call without `toolConfig` and with a synthesis instruction; streamed in
  `ask_stream`. *If not built*: the loop stops without an answer; the source asks for an agent that recovers.
- **The same limit and final turn on `OpenAIBaseClient.ask` / `ask_stream`.** *If not built*: Mantle stays
  unbounded on `ask()`.
- **Live E2E module** over `nova-pro`, `nova-lite`, `nova-micro`, `nova-2-lite`, checking: recovery at
  `max_iterations` with a tool that always fails; key auth on botocore ≥ 1.40.61; `prompt_cache=True`
  accepted with cache usage reported; tool calls executed the expected number of times. A Mantle leg
  repeats the `max_iterations` check on `openai.gpt-oss-120b` (Mantle serves no Nova model).
  *If not built*: the consistency the source asks for cannot be shown.
- **Unit test calling `load_token(signing_name="bedrock")`.** *If not built*: the regression returns
  unnoticed, because the shared venv hides it.

### What Changes

- **`A/bedrock.py`::`_StaticBedrockTokenProvider.load_token`** — accept `**kwargs`. *Evidence*: F001, F002
- **`A/bedrock.py`::`BedrockConverseBase.ask`, `resume`** — `while True` becomes a bounded loop plus the
  final turn. *Evidence*: F003
- **`A/bedrock.py`::`BedrockConverseBase.ask_stream`** — the fixed `_max_tool_rounds = 25` is replaced by
  `max_iterations`, and the silent exit by the streamed final turn. *Evidence*: F003
- **`packages/ai-parrot/src/parrot/clients/openai_base.py`::`OpenAIBaseClient`** — same two changes at
  line 640 and lines 1380-1386. *Evidence*: F005
- **`sdd/specs/google-tool-loop-guards.spec.md`** — a note that FEAT-1015 takes the Bedrock and OpenAI part
  of the deferred extension. *Evidence*: F015

### What's Untouched (Non-Goals)

- Prompt-cache code: `promptCaching` is already gone on `dev` (PR #2357). FEAT-1015 only verifies it live.
- `AbstractClient._execute_tool`, `__init_subclass__` and `parrot/clients/tool_loop_guard.py` (FEAT-1013).
- `AnthropicClient` round limit (stays with the FEAT-1013 extension).
- `PageIndexToolkit` error messages for an unknown `doc_id` (guided tool errors are a FEAT-1013 non-goal).
- Boto pins in any `pyproject.toml`.
- Deferred: adopting `ToolLoopGuard` (spiral halt, `loop_note`) in the Bedrock and OpenAI loops — once
  FEAT-1013 M1/M2 are on `dev`.
- Deferred: a wiki page for Bedrock Converse / Nova (auth, prompt cache, round limit) — none exists today
  (F018); build it if the spec's docs policy requires one.

### Patterns to Follow

- `GoogleGenAIClient`: `max_iterations` as a call parameter, tools disabled for one synthesis turn at the cap. *Evidence*: F006
- `_finalize_budgeted`: how a tools-disabled attempt is dispatched under the token budget. *Evidence*: F003
- `test_bedrock_live_matrix.py`: markers, credential preflight, "model unavailable" → skip. *Evidence*: F009

### Integration Risks

- **Overlap with FEAT-1013**: both features edit client tool loops in the same week. Mitigation: FEAT-1015
  touches no file FEAT-1013 lists except through the spec note; land FEAT-1013 first if it is ready, then
  rebase. *Evidence*: F013, F015
- **Lower streaming cap**: default 15 replaces 25 for every OpenAI-compatible client and for Bedrock
  streams; a flow that needs 16-25 rounds now gets a forced answer. Mitigation: per-call and per-client
  override, called out in the changelog. *Evidence*: F003, F005
- **Mantle live leg**: Mantle serves no Nova model, so the four-model matrix covers Converse only. A live
  probe on 2026-12-11 with `AWS_NOVA_API_KEY` got 200 from `bedrock-mantle.us-east-2` (`/v1/models` lists 50
  ids, none with `nova`; `openai.gpt-oss-120b` answers; `amazon.nova-2-lite-v1:0` is 404) and 403 from
  `us-east-1`. The four Nova ids answer 200 on Converse in us-east-2. Mitigation: the Mantle leg of the live
  test uses a Mantle-native model (`openai.gpt-oss-120b`, the client default) in us-east-2; the earlier note
  that the key is denied on Mantle (2026-12-07) no longer holds. *Evidence*: F005, F009
- **Release gap**: installed releases still send `promptCaching`; the fix reaches users only with the next
  release. *Evidence*: F004

---

## 4. Confidence Map

| ID | Claim | Evidence | Confidence | Reasoning |
|----|-------|----------|------------|-----------|
| C1 | `BedrockConverseBase.ask()` and `resume()` have no round limit | F003 | high | `while True` at 1424 and 2186, re-checked |
| C2 | `ask_stream()` stops at 25 rounds with no final turn | F003 | high | 1850-1856 and the exit at 2046-2057 read |
| C3 | A tool exception becomes an error `toolResult` and the loop continues | F003, F010 | high | 1607-1616, 2030-2039, 2333 |
| C4 | The q03 run went through the unbounded `ask()` path | F010, F017 | medium | ~100 rounds exceeds the stream cap; the benchmark output is not in the repo |
| C5 | `load_token(self)` raises `TypeError` on botocore ≥ 1.40.61 | F001, F002 | medium | call sites read in 1.35.36, 1.40.61 and 1.41.5; traceback not reproduced |
| C6 | The defect is not specific to 1.41.5; `uv.lock` resolves 1.40.61 | F002, F014 | high | `uv.lock:4315-4316` |
| C7 | No `signing_name` fix exists on any ref | F012 | high | pickaxe over all refs is empty |
| C8 | `promptCaching` is not sent on `dev`; the removal is unreleased | F004 | high | no writer found; `branch`/`tag --contains` checked |
| C9 | Mantle is affected only by the round limit | F005 | high | overrides only `__init__` |
| C10 | `OpenAIBaseClient.ask()` is uncapped; its stream loop caps at 25 | F005 | high | `openai_base.py:640`, `1380-1386` |
| C11 | FEAT-1013 code is not on `dev` | F013, F015 | high | `tool_loop_guard.py` absent; remote feature branch exists |
| C12 | A change in `BedrockConverseBase` covers `NovaClient` and `BedrockConverseClient` | F008 | high | no text override in `NovaClient` |
| C13 | The final turn can reuse the shape of `_finalize_budgeted` | F003 | medium | signature and role read, body not read |
| C14 | The live Mantle leg can run with the current key in us-east-2, on a Mantle-native model; Mantle has no Nova model | F005, F009 | high | live probe 2026-12-11: `/v1/models` 200 (50 ids, no `nova`), `openai.gpt-oss-120b` 200, us-east-1 403 |
| C15 | `nova-pro`, `nova-lite`, `nova-micro` and `nova-2-lite` all answer on Converse with the current key | F008 | high | live probe 2026-12-11, `us.*` profiles in us-east-2, 200 each |

Distribution: **12** high, **3** medium, **0** low.

---

## 5. Open Questions

### Resolved (during proposal phase)

- [x] **How should FEAT-1015 implement the round limit relative to FEAT-1013?** — *Resolved*: "Independiente" —
  its own `max_iterations` and final turn, without the guard. *Resolves claims*: C11
- [x] **Does the `OpenAIBaseClient` (Mantle) limit enter FEAT-1015?** — *Resolved*: "Converse + OpenAIBase".
  *Resolves claims*: C9, C10
- [x] **Which models for the live E2E?** — *Resolved*: "Los cuatro" — `nova-pro`, `nova-lite`, `nova-micro`,
  `nova-2-lite`. *Resolves claims*: C12
- [x] **Default round limit?** — *Resolved*: 15, as in `GoogleGenAIClient`. *Resolves claims*: C2

### Unresolved (defer to spec / implementation)

- [ ] **Where does the live run get botocore ≥ 1.40.61?** — *Owner*: tbd. *Blocks claims*: C5
  *Plausible answers*: a) an overlay environment (`uv run --with`), never the shared venv · b) bring the
  shared venv in line with `uv.lock` first
- [ ] **Which entry point did the q03 benchmark use, and where is its output?** — *Owner*: Jesus Lara.
  *Blocks claims*: C4. *Plausible answers*: a) `ask()` · b) `ask_stream()` with several calls per round

---

## 6. Recommended Next Step

**`/sdd-spec FEAT-1015`** — *Rationale*: every change site is localized and verified, the four scope
decisions are answered, and no architectural fork is left.

Checks the spec should make first: read the body of `_finalize_budgeted`; reproduce the `load_token`
`TypeError` in an overlay environment with botocore 1.41.5; read the `real_llm` gate in `tests/conftest.py`.

### Alternatives

- **`/sdd-brief`** for the `load_token` fix alone, if key auth must be unblocked before the rest.
- **`/sdd-brainstorm FEAT-1015`** — only if the independent limit versus the FEAT-1013 guard is reopened.

---

## 7. Research Audit

The research state is local only: `sdd/state/FEAT-1015/` was removed from git at the owner's request
(it had been committed by accident in `901a9a020b`).

| Artifact | Path |
|----------|------|
| State checkpoints | `sdd/state/FEAT-1015/state.json` |
| Source (raw) | `sdd/state/FEAT-1015/source.md` |
| Research plan | `sdd/state/FEAT-1015/research_plan.json` |
| Findings (digests) | `sdd/state/FEAT-1015/findings/F001-*.md` … `F018-*.md` (lane originals in `findings/.audit/`) |
| Synthesis (JSON) | `sdd/state/FEAT-1015/synthesis.json` |

**Budget consumed** (profile `default`, three parallel lanes):
- Files read: 21 / 40
- Grep calls: 20 / 25
- Git calls: 11 / 10 (one over; Q046 skipped)
- Wall time: about 330 s / 300 s (the codebase lane overran)
- Truncated: **no** — skipped: Q028, part of Q024, Q046

**Citation check**: done inline on the decisive citations (22 anchors, all found); the probe agent was not
used. Line numbers quoted for the FEAT-1013 spec were corrected to 83 and 805.

**Mode determination**: `auto` → `enrichment` (defects with a known cause plus requested deliverables).

---

## 8. Provenance

| Field | Value |
|-------|-------|
| Generated by | `/sdd-proposal v1.0` |
| Synthesis prompt | `sdd/templates/synthesis.prompt.md v1.0` |
| Plan prompt | `sdd/templates/research_plan.prompt.md v1.0` |
| Schema versions | state=1.0, synthesis=1.0, research_plan=1.0 |
| Operator | Claude Code (Jesus Lara) |
