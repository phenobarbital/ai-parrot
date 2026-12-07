---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-client-amazon]
tags: [amazon-ergo, bedrock, sdd-coder, dev-loop, code-seat, benchmark]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/dev_loop/nova-backend.md
    - wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  api_modules:
    - parrot.flows.dev_loop.models.nova
    - parrot.flows.dev_loop.dispatchers.nova
---

# Feature Specification: Amazon Ergo 1.0 as a Bedrock model and sdd-coder code seat

**Feature ID**: FEAT-964
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: next release

> Source: `sdd/proposals/amazon-ergo-code-seat.proposal.md` (research state: `sdd/state/FEAT-964/`).
> FEAT-964 was reserved during the proposal phase (ledger label `amazon-argo-code-seat`, a typo of
> this slug); it is used verbatim and no second ID was reserved.
>
> **Revision 2026-12-07 — default profile `us.`, not `global.`** The project's Bedrock key was rotated;
> its IAM policy allows only regional US inference profiles in us-east-2 (`global.amazon.ergo-1.0` → 403,
> `us.amazon.ergo-1.0` → 200, verified live). `REQUIRES_REGION_PREFIX["ergo-1.0"]` is now `"us"`, and the live
> tests, unit tests and the benchmark Ergo arm use `us.amazon.ergo-1.0`. G1, AC1 and the M1 test rows below are
> updated; any other `global.amazon.ergo-1.0` in this spec is the original research record.
>
> **Revision 2026-12-07 (b) — Ergo output floor 32,768, not 8,192.** The 8,192 floor failed the benchmark twice:
> on 2026-12-05 and on the 2026-12-07 `us.` re-run, Ergo's first edit turn spent the whole budget on reasoning
> and stopped on `max_tokens` with no tool call (TASK-6052 Completion Note). An Ergo-only run at 32,768 passed
> 109/109 with clean lint in 12 turns (29,420 output tokens in total, no turn near the limit).
> `MODEL_MIN_OUTPUT_TOKENS["amazon.ergo-1.0"]` is now `32_768` (the seat profile's own maximum), and the benchmark's
> Ergo arm requests `ERGO_MAX_TOKENS = 32_768`. G3, M3's responsibility, AC7, the M3 floor test row and the
> "Empty answers" / "Quota reservation" risks below are updated. TASK-6052's gate is re-evaluated by a full
> 4-way re-run with this budget, and TASK-6053 reads that report. Because the seat now uses the `us.` profile, the
> deferred `us.amazon.ergo-1.0` price row (§1) is triggered: TASK-6053 configures the seat as
> `us.amazon.ergo-1.0` and prices it at the US cross-Region rate, $1.10 in / $3.30 out per 1M tokens (AWS model card).

---

## 1. Motivation & Business Requirements

### Problem Statement

Amazon Ergo 1.0 must be usable as a Bedrock model and as an `sdd-coder` code seat, starting with the
model tables and a real-credential test, and the seat must be justified by comparing four
implementations of one known-good piece of code.

Research found one fact that reshapes the work: **Ergo is not served on bedrock-mantle**, the only
surface the existing `nova` coding seat talks to, so adding a roster line is not enough. Ergo is
served on bedrock-runtime through the inference profiles `global.amazon.ergo-1.0` and
`us.amazon.ergo-1.0`. A live call showed that the OpenAI-compatible route of bedrock-runtime accepts
the exact tool-calling request the `nova` dispatcher already sends. Ergo also rejects any
`temperature` other than 1 (HTTP 400) and always reasons, which consumes output tokens.

### Goals

- **G1** — Ergo resolves through the Amazon model tables: public id `ergo-1.0` → `us.amazon.ergo-1.0` (revised 2026-12-07; was `global.`).
- **G2** — A real-credential test proves Ergo answers on Converse and completes one tool-calling
  round on the OpenAI-compatible bedrock-runtime route, and cannot pass by being skipped.
- **G3** — The `nova` backend sends Ergo to bedrock-runtime while every other nova model stays on
  bedrock-mantle; Ergo requests carry no `temperature` and at least 32,768 output tokens (revised 2026-12-07).
- **G4** — A one-off, 4-way coding comparison exists: the repository's own code, Ergo, codex
  `gpt-5.6-luna`, and agy with `gemini-4-hydrogen`; scored by executed checks first and then by a
  provenance-blind verdict from Fable.
- **G5** — Ergo ships as a plain seat in the roster template, with its price row and console catalog
  entry, **only if** its benchmark candidate passes the deterministic checks.

### Non-Goals (explicitly out of scope)

- The existing Mantle seats and the meaning of `DEV_LOOP_NOVA_MANTLE_BASE_URL` do not change.
- The agy reviewer ban and `JUDGE_BACKENDS` do not change; agy only produces a candidate.
- `packages/ai-parrot/src/parrot/clients/base.py` is not touched.
- The operator-local, git-ignored `.parrot/mcp-toolkits.yaml` is not edited (the operator adds the
  seat there by hand; §10 documents the line).
- The pre-existing mismatch where the roster probe accepts `BEDROCK_MANTLE_API_KEY` but the nova
  dispatcher reads only `AWS_NOVA_API_KEY` is not fixed here.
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
- Deferred: a separate config key for the bedrock-runtime base URL — an operator needing the Ergo
  route in a different region than the Mantle seats.
- Deferred: a price row for `us.amazon.ergo-1.0` — a seat configured with the `us.` profile.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:66f25cc009256d3ed2b98e2c660f300ecddba5fcf4ad34425ba5d1a949dfadd7 evaluation_digest=sha256:73c1679077856505ca457748844144f9d3c1d6873e882c5a826c23d5d0d6af84 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Work proceeds in the order the requester set: tables → live test → route → benchmark → seat.

1. **Tables.** Three rows in `clients/amazon/models.py`: the `AmazonModel` member, the
   `PUBLIC_TO_BEDROCK` row (`ergo-1.0` → `amazon.ergo-1.0`) and the `REQUIRES_REGION_PREFIX` row
   (`global`). `translate()` needs no code change.
2. **Live test.** Ergo joins the Converse list of the live matrix, and a new probe sends one
   tool-calling round through the dispatcher's own client factory and argument builder. Ergo probes
   are *strict*: an "unavailable" classification fails instead of skipping.
3. **Route.** The endpoint is chosen per model inside the `nova` backend. A model whose bare id is in
   `RUNTIME_OPENAI_MODELS` gets `https://bedrock-runtime.<region>.amazonaws.com/openai/v1`; every
   other model keeps the Mantle URL. The seat stays `backend: nova, model: global.amazon.ergo-1.0`.
   The same bare-id lookup removes `temperature` and raises `max_tokens` to the model's floor.
4. **Benchmark.** A new package `benchmarks/coder_seat_compare/` gives one task to three models: fill
   in the bodies of `translate()` and its three helpers in a copy of `clients/amazon/models.py`, with
   the docstrings and `test_bedrock_models.py` as the specification. The repository's own file is the
   fourth candidate. Each candidate is scored by the same executed checks; then Fable
   (`claude-fable-5-2` through the `claude` CLI) ranks the four with labels shuffled and provenance
   removed. The run is offline unless `--live` is passed.
5. **Seat.** The seat line, price row and catalog entry are added only when the committed report
   says Ergo's candidate passed every pinned test.

`gpt-5.6-luna` is a seat only in the operator-local roster; the shipped template replaced it with
`gpt-5.6-sol`. It is a strong model run by the Codex harness, so the report must state that Ergo is
compared against a stronger model in a different harness, not against a peer on the same tool loop.

### Component Diagram

```
roster seat {backend: nova, model: global.amazon.ergo-1.0}
        │
NovaCodeDispatcher._create_mantle_client(llm)
        │  bare id in RUNTIME_OPENAI_MODELS ?
        ├── yes ─→ bedrock-runtime.<region>.amazonaws.com/openai/v1   (Ergo)
        └── no  ─→ bedrock-mantle.<region>.api.aws/v1                 (qwen, kimi, glm, …)

benchmarks/coder_seat_compare
  task.py ──→ workspace (models.py with 4 bodies removed + pinned tests + TASK.md)
  arms.py ──→ reference │ ergo (NovaCodeDispatcher) │ codex gpt-5.6-luna │ agy gemini-4-hydrogen
  score.py ─→ pinned tests + ruff + size + time/tokens/cost      (executed, per candidate)
  judge.py ─→ shuffled, unlabeled packet ─→ claude-fable-5-2 ─→ verdict
  report.py → results/results.json + results/report.md
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `parrot.clients.amazon.models` tables | extends | three rows; `translate()` unchanged |
| `NovaCodeDispatcher` | modifies | per-model base URL; temperature dropped for fixed-temperature models |
| `effective_max_tokens` | modifies | strips the inference-profile prefix; applies a per-model floor |
| `BedrockMantleClient` | uses | already accepts `base_url`; no change |
| `LLMCodeDispatcher.dispatch` | uses | the benchmark's Ergo arm runs the production seat loop |
| `GoogleCodingDispatcher` argv shape | mirrors | the agy arm uses the same `--print … --model` flags |
| live matrix `_probe_ask` | modifies | gains `strict` |
| `aws.bedrock.json`, `catalog.py`, roster template | extends | one entry each, gated on the benchmark |

### Data Models

```python
# benchmarks/coder_seat_compare/models.py
class ArmRun(BaseModel):
    arm: Literal["reference", "ergo", "codex", "agy"]
    model: str | None
    launched: bool
    failure_reason: str | None
    elapsed_ms: int | None
    turns: int | None
    input_tokens: int | None      # None when the arm left no usage trace — never 0
    output_tokens: int | None
    cost_usd: float | None        # None when tokens or price are unknown — never 0.0

class Score(BaseModel):
    arm: str
    tests_passed: int
    tests_total: int
    lint_clean: bool
    changed_lines: int
    deterministic_pass: bool      # tests_passed == tests_total

class Verdict(BaseModel):
    ranking: list[str]            # blind labels, best first
    notes: dict[str, str]         # blind label -> rationale
    label_map: dict[str, str]     # blind label -> arm, attached AFTER the judge answered

class CompareReport(BaseModel):
    task_sha256: str
    seed: int
    runs: list[ArmRun]
    scores: list[Score]
    verdict: Verdict | None       # None for an offline run
    limits: list[str]
```

### New Public Interfaces

Only the constants and helpers named in the §3 Interface Skeletons, and the CLI
`python -m benchmarks.coder_seat_compare [--live] [--output-dir DIR] [--seed N]`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M1: Ergo rows in the Amazon model tables | R6 | `translate()` and `_repair_unprefixed_id` drive off the tables — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py:83`, `:152`, `:402` | G1, AC1 | three rows | ~4 |
| M2: Live Ergo tests | R2 | `_probe_ask`, `_classify`, the `real_llm` gate — verified: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py:153`, `packages/ai-parrot/tests/conftest.py:41` | G2, AC2, AC3 | test code only | ~0 |
| M3: Per-model endpoint and Ergo-safe arguments in the `nova` backend | R7 | `BedrockMantleClient(base_url=…)` — verified: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py:117`; `effective_max_tokens` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py:59`. Nothing selects an endpoint per model: Does NOT Exist `RUNTIME_OPENAI_MODELS` / a per-seat endpoint field (query: `grep -rn "bedrock-runtime" packages/ai-parrot/src/parrot/flows/dev_loop/`, `grep -n "base_url\|endpoint" packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py`) | G3, AC4–AC7 | 3 constants, 2 helpers, 1 method, 2 edited branches | ~60 |
| M4: 4-way comparison harness | R7 | conventions of `benchmarks/sdd_lsp` (subprocess seats in isolated directories, offline by default, missing trace is not zero cost) — verified: `benchmarks/sdd_lsp/runner.py:350`; `CostCalculator.cost_usd` — verified: `packages/ai-parrot/src/parrot/observability/cost/calculator.py:235`; `LLMCodeDispatcher.dispatch` — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:167`. Nothing compares several coders on one task with a judge: Does NOT Exist `benchmarks/coder_seat_compare` (query: `git ls-files benchmarks`, `grep -rln "judge" benchmarks/`) | G4, AC8–AC11 | 1 package, 6 small modules | ~380 |
| M5: Live benchmark run and committed report | R2 | M4's CLI | G4, AC12 | none (two generated result files) | ~0 |
| M6: Ergo seat, price and catalog entry | R6 | seat is pure config — verified: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:25`; price table — verified: `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json:20`; console list — verified: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py:357` | G5, AC13, AC14 | one line per file | ~8 |

Totals: 6 modules — reuse 2 · stdlib/platform 0 · dependency 0 · single change 2 · new 2 · deferred 8 · est. new LOC ~450

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that
  is not here goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M1 | yes | exact rows in the skeleton | — |
| M2 | yes | list entry, `strict` parameter, one new test with the stated assertions | — |
| M3 | yes | constants, signatures and behaviour fixed in the skeleton | — |
| M4 | yes | file layout, models, CLI flags and arm argv fixed below | — |
| M5 | no | — | host-only: needs real credentials, `codex`, `agy` and `claude` on PATH, and spends money |
| M6 | yes | exact lines in the skeleton | gated on M5's report (AC13) |

### Module 1: Ergo rows in the Amazon model tables
- **Path**: `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py`,
  `packages/ai-parrot/tests/models/test_bedrock_models.py`
- **Responsibility**: make `ergo-1.0` a known public id that translates to the global inference profile.
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py
  REQUIRES_REGION_PREFIX = {            # verified: models.py:83 (last row before the new one)
      ...,
      "ergo-1.0": "global",
  }
  PUBLIC_TO_BEDROCK = {                 # verified: models.py:152
      ...,
      "ergo-1.0": "amazon.ergo-1.0",
  }
  class AmazonModel(...):               # verified: models.py:402
      ERGO_1_0 = "ergo-1.0"
  ```

### Module 2: Live Ergo tests
- **Path**: `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py`
- **Responsibility**: real-credential proof for Converse and for the OpenAI-compatible runtime route.
- **Depends on**: Module 1 (public id), Module 3 (route and arguments)
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py
  STRICT_MODELS: frozenset[str] = frozenset({"ergo-1.0", "global.amazon.ergo-1.0"})

  async def _probe_ask(client, model: str, *, strict: bool = False) -> None:  # verified: :153
      """As today; with strict=True an 'unavailable' classification raises AssertionError
      instead of calling pytest.skip."""

  # "ergo-1.0" is appended to CONVERSE_MODELS (verified: :194); the Converse test passes
  # strict=(model in STRICT_MODELS).

  @pytest.mark.real_llm
  async def test_ergo_runtime_openai_tool_round() -> None:
      """Build the client with NovaCodeDispatcher._create_mantle_client("nova:global.amazon.ergo-1.0")
      and the arguments with NovaCodeDispatcher._completion_args for one trivial tool; send one
      request and assert: no exception, exactly one well-formed tool call, finish reason is a tool
      call, and 'temperature' is absent from the arguments. Never skips."""
  ```

### Module 3: Per-model endpoint and Ergo-safe arguments in the `nova` backend
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py`,
  `packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py`,
  `packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py`
- **Responsibility**: route Ergo to bedrock-runtime without moving any other nova model; never send
  Ergo a temperature; never send it fewer than 32,768 output tokens (revised 2026-12-07; was 8,192).
- **Depends on**: nothing
- **Interface Skeleton**:
  ```python
  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py
  MODEL_MAX_OUTPUT_TOKENS: dict[str, int] = {       # verified: models/nova.py:51
      ...,
      "amazon.ergo-1.0": 131_072,
  }
  MODEL_MIN_OUTPUT_TOKENS: dict[str, int] = {"amazon.ergo-1.0": 32_768}   # revised 2026-12-07; was 8_192
  """Output floor for models whose reasoning is billed as output."""
  RUNTIME_OPENAI_MODELS: frozenset[str] = frozenset({"amazon.ergo-1.0"})
  """Bare ids served on bedrock-runtime's OpenAI-compatible route and NOT on bedrock-mantle."""
  FIXED_TEMPERATURE_MODELS: frozenset[str] = frozenset({"amazon.ergo-1.0"})
  """Bare ids that reject any temperature other than their default."""

  def bare_model_id(model: str) -> str:
      """Return *model* without a leading inference-profile prefix
      (us. / eu. / apac. / au. / global.); any other id is returned unchanged."""

  def effective_max_tokens(model: str, requested: int, logger: logging.Logger) -> int:  # verified: :59
      """As today, plus: the lookup uses bare_model_id(model), and a request below the model's
      MODEL_MIN_OUTPUT_TOKENS floor is raised to it (logged at INFO). Never raises."""

  # modifies packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py
  class NovaCodeDispatcher(LLMCodeDispatcher):       # verified: dispatchers/nova.py:66
      @staticmethod
      def _resolve_base_url(model: str | None) -> str:
          """Return the bedrock-runtime OpenAI-compatible URL
          (https://bedrock-runtime.<DEV_LOOP_NOVA_MANTLE_REGION>.amazonaws.com/openai/v1) when
          bare_model_id(model) is in RUNTIME_OPENAI_MODELS; otherwise _resolve_mantle_base_url().
          Raises DispatchExecutionError exactly as _resolve_mantle_base_url does.
          # shortcut: the runtime route reuses the Mantle region, split when an operator needs two regions"""

      # _create_mantle_client (verified: :93): base_url=self._resolve_base_url(model) replaces
      #   base_url=self._resolve_mantle_base_url() (verified: :140); "temperature" from model_args is
      #   not copied into init_params for a FIXED_TEMPERATURE_MODELS model (verified: :133).
      # _completion_args (verified: :176): "temperature" is omitted for a FIXED_TEMPERATURE_MODELS
      #   model (verified: :198).
  ```

### Module 4: 4-way comparison harness
- **Path**: `benchmarks/coder_seat_compare/` (`__init__.py`, `__main__.py`, `models.py`, `task.py`,
  `arms.py`, `score.py`, `judge.py`, `report.py`), `tests/benchmarks/test_coder_seat_compare.py`
- **Responsibility**: materialize the task, run the arms in isolated directories, score every
  candidate with the same executed checks, obtain a blind verdict, write the report.
- **Depends on**: Module 3 (the Ergo arm runs the production seat route)
- **Interface Skeleton**:
  ```python
  # benchmarks/coder_seat_compare/task.py  (new)
  TARGET_FUNCTIONS: tuple[str, ...] = ("translate", "_repair_unprefixed_id", "_is_bedrock_id", "_public_ids_for")
  SOURCE_FILE = "packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py"
  TEST_FILE = "packages/ai-parrot/tests/models/test_bedrock_models.py"

  def blank_functions(source: str, names: Sequence[str]) -> str:
      """Return *source* with the body of each named top-level function replaced by
      `raise NotImplementedError`, keeping signature and docstring. Raises ValueError when a
      name is missing."""

  def materialize(repo_root: Path, workdir: Path) -> str:
      """Write models.py (blanked), the pinned test file and TASK.md into *workdir*; return the
      sha256 of the three files. *workdir* must be empty and outside the repository."""

  # benchmarks/coder_seat_compare/arms.py  (new)
  CODEX_MODEL = "gpt-5.6-luna"
  AGY_MODEL = "gemini-4-hydrogen"
  ERGO_MODEL = "global.amazon.ergo-1.0"
  ARM_TIMEOUT_S = 900.0

  def codex_argv(workdir: Path, prompt: str) -> list[str]:
      """`codex exec --ephemeral --sandbox workspace-write --cd <workdir> -m gpt-5.6-luna
      --ignore-user-config <prompt>`; the caller redirects stdin from /dev/null."""

  def agy_argv(prompt: str) -> list[str]:
      """`agy --print <prompt> --output-format stream-json --model gemini-4-hydrogen`
      (flags as GoogleCodingDispatcher builds them — verified: dispatchers/google_coding.py:525)."""

  async def run_cli_arm(arm: str, argv: list[str], workdir: Path) -> ArmRun:
      """Launch argv with cwd=workdir (never through a shell), enforce ARM_TIMEOUT_S, and record
      launch failure, non-zero exit or timeout as failure_reason. Token counts stay None unless
      the CLI's own output reports them."""

  async def run_ergo_arm(workdir: Path, prompt: str) -> ArmRun:
      """Run the task through NovaCodeDispatcher.dispatch (verified: dispatchers/llm.py:167) with
      a NovaCodeDispatchProfile(model=ERGO_MODEL, max_tokens=ERGO_MAX_TOKENS) and cwd=workdir (32,768 since 2026-12-07)."""

  # benchmarks/coder_seat_compare/score.py  (new)
  def score_candidate(arm: str, candidate: Path, pristine_tests: Path) -> Score:
      """Run the pinned tests from *pristine_tests* (never the copy the arm could edit) against
      *candidate* in a subprocess where it stands in for parrot.clients.amazon.models, run
      `ruff check` on it, and count changed lines against the blanked file. The candidate is
      never imported into the harness process."""

  # benchmarks/coder_seat_compare/judge.py  (new)
  JUDGE_MODEL = "claude-fable-5-2"

  def build_packet(candidates: Mapping[str, str], scores: Sequence[Score], seed: int) -> tuple[str, dict[str, str]]:
      """Return (prompt, label_map). Candidates are shuffled with *seed* and labelled A–D; the
      prompt carries the task text, each candidate's code and its executed-check results, and no
      arm name, model name or file path."""

  async def judge(packet: str) -> Verdict:
      """Run `claude -p <packet> --model claude-fable-5-2 --output-format json` and parse a
      ranking plus one note per label. Raises ValueError on output that is not the expected
      JSON or that names a label not in the packet."""

  # benchmarks/coder_seat_compare/__main__.py  (new)
  def main(argv: list[str] | None = None) -> int:
      """`--live` runs the three model arms and the judge; without it only the reference arm is
      materialized and scored (no network, no cost). Writes results.json and report.md under
      --output-dir (default benchmarks/coder_seat_compare/results). Exit 0 when the report was
      written, 1 otherwise."""
  ```

### Module 4 security amendment — issue:b36dd84c7401

Approved by the requester on 2026-12-05. Deterministic scoring requires Linux,
Bubblewrap, and a system CPython runtime under `/usr`. This extends M4's binding
Necessity Ladder and dependency declaration; no new public API or source file is
needed. Modify only `score.py`, `task.py`, `__main__.py` and the existing harness tests.

- Run candidate pytest exclusively in Bubblewrap with private network/PID/IPC
  namespaces, dropped capabilities, no inherited stdin or environment, and bounded
  execution with descendant cleanup. Missing or unusable containment raises a clear
  infrastructure error; never retry the candidate on the host.
- Build an allowlist filesystem containing the system interpreter, standard library
  and system shared-library directories, selected pytest package trees, immutable
  copied candidate/test/shim inputs, private scratch space and a result directory.
  Do not bind the checkout, home, host temporary directories, environment files,
  or shared virtual environment. Disable site startup and pytest plugin autoload.
- The shim creates synthetic `parrot.clients.amazon` namespaces instead of importing
  the real packages, then loads only the candidate as `parrot.clients.amazon.models`.
- Preserve the scoring signature and reference/blanked behavior. Test actual canary
  reads/writes, inherited secrets, network denial, immutable inputs, unavailable
  containment, and timeouts. Reject symlinked result files before host parsing.
- Model-generation arms retain their documented directory-only limits. Resource
  quotas and resistance to forged test results are outside this amendment; filesystem,
  environment and network containment do not prove an adversarial score is truthful.

### Module 5: Live benchmark run and committed report
- **Path**: `benchmarks/coder_seat_compare/results/results.json`, `.../results/report.md` (generated)
- **Responsibility**: one `--live` run from the host; commit both files unedited.
- **Depends on**: Modules 1, 3, 4
- **Interface Skeleton**: none — no code. `report.md` must contain: the per-arm table (tests,
  lint, changed lines, time, turns, tokens, cost), the blind ranking with the label map, and a
  **Limits** section stating (a) one task, (b) Ergo is compared against a strong model in the Codex
  harness, (c) isolation is by directory, (d) any arm that failed to launch.

### Module 6: Ergo seat, price and catalog entry
- **Path**: `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml`,
  `examples/sdd-coder-mcp.yaml`, `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`,
  `wiki/sdd-tooling/dev_loop/nova-backend.md`,
  `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`, `tests/sdd_scripts/test_price_coverage.py`
- **Responsibility**: ship Ergo as a plain (not strong) seat.
- **Depends on**: Module 5 — only when `results.json` shows `deterministic_pass: true` for the
  `ergo` arm. Otherwise the task closes `done-with-issues` with the report as evidence and none of
  these files change.
- **Interface Skeleton**:
  ```yaml
  # sdd-coder.yaml and examples/sdd-coder-mcp.yaml — after the qwen seat line; NOT in strong_models
  - {label: ergo,        kind: mcp,    backend: nova,          model: global.amazon.ergo-1.0}
  ```
  ```json
  "global.amazon.ergo-1.0": { "input_per_1m": 1.0, "output_per_1m": 3.0 }
  ```
  `catalog.py`: `"global.amazon.ergo-1.0",` appended to the nova model list.
  `test_price_coverage.py`: `("aws.bedrock", "global.amazon.ergo-1.0"),` appended to `priced`.

---

## 4. Test Specification

### Unit Tests
| Test | Module | Description |
|---|---|---|
| `test_ergo_public_id_translates_to_us_profile` | M1 | `translate("ergo-1.0") == "us.amazon.ergo-1.0"`; `AmazonModel.ERGO_1_0.value == "ergo-1.0"` |
| `test_ergo_prefixed_ids_pass_through` | M1 | `global.amazon.ergo-1.0` and `us.amazon.ergo-1.0` are returned verbatim |
| `test_ergo_bare_base_id_gets_default_prefix` | M1 | `translate("amazon.ergo-1.0") == "us.amazon.ergo-1.0"` (the base id cannot be invoked in-region) |
| `test_bare_model_id_strips_only_profile_prefixes` | M3 | `global.`/`us.` removed; `qwen.…`, `zai.…` and `amazon.ergo-1.0` unchanged |
| `test_ergo_floor_raises_small_request` | M3 | `effective_max_tokens("us.amazon.ergo-1.0", 4096, …) == 32_768` (and 8192 → 32_768) |
| `test_floor_does_not_touch_other_models` | M3 | a Mantle id keeps its requested value |
| `test_ergo_uses_runtime_base_url` | M3 | the client built for `nova:global.amazon.ergo-1.0` has the bedrock-runtime `/openai/v1` URL |
| `test_mantle_model_keeps_mantle_base_url` | M3 | the client built for `nova:qwen.qwen3-coder-480b-a35b-instruct` in the same process keeps the Mantle URL |
| `test_ergo_completion_args_omit_temperature` | M3 | no `temperature` key even when the profile sets one; present for a Mantle model |
| `test_ergo_client_init_drops_temperature` | M3 | `model_args={"temperature": 0.2}` is not forwarded for Ergo |
| `test_blank_functions_keeps_signature_and_docstring` | M4 | the four bodies become `raise NotImplementedError`; missing name → `ValueError` |
| `test_reference_candidate_scores_full_pass` | M4 | the repository file scores `deterministic_pass` |
| `test_blanked_candidate_fails_deterministic_checks` | M4 | the blanked file does not pass |
| `test_packet_hides_provenance` | M4 | the packet contains no arm name, model id or path; `label_map` is a permutation fixed by the seed |
| `test_missing_usage_is_none_not_zero` | M4 | an arm without a trace reports `None` tokens and cost |
| `test_offline_run_makes_no_subprocess_for_model_arms` | M4 | without `--live` no model CLI and no judge is launched |
| `test_judge_rejects_unknown_label` | M4 | malformed or foreign-label output raises `ValueError` |
| `test_bundled_tables_price_the_published_roster_models` (extended) | M6 | the Ergo row resolves to a cost |

### Integration Tests
| Test | Description |
|---|---|
| `test_ergo_runtime_openai_tool_round` (`real_llm`) | one tool-calling round on bedrock-runtime through the dispatcher's own factory and arguments |
| Converse matrix case `ergo-1.0` (`real_llm`, strict) | Ergo answers through `BedrockConverseClient` with the public id |

### Validation Contract

tests:
- packages/ai-parrot/tests/models/test_bedrock_models.py
- packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py
- packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- tests/sdd_scripts/test_price_coverage.py
- tests/benchmarks/test_coder_seat_compare.py
markers: none

### Test Data / Fixtures

No new shared fixtures. Benchmark tests use `tmp_path` workspaces and the repository's own
`models.py` / `test_bedrock_models.py` as input.

---

## 5. Acceptance Criteria

- [ ] **AC1** — `translate("ergo-1.0")` returns `us.amazon.ergo-1.0`; `AmazonModel.ERGO_1_0` exists;
      `translate("amazon.ergo-1.0")` returns `us.amazon.ergo-1.0`.
- [ ] **AC2** — With `PARROT_TEST_REAL_LLM=1` and Bedrock credentials, the Converse case for `ergo-1.0`
      passes, and an "unavailable" error for it is a FAIL, not a SKIP.
- [ ] **AC3** — With the same opt-in, `test_ergo_runtime_openai_tool_round` passes: one well-formed
      tool call returned by `global.amazon.ergo-1.0` on bedrock-runtime.
- [ ] **AC4** — A `nova` client for an Ergo id targets
      `https://bedrock-runtime.<region>.amazonaws.com/openai/v1`.
- [ ] **AC5** — A `nova` client for any id not in `RUNTIME_OPENAI_MODELS` targets the same Mantle URL
      as before this feature, in the same process as an Ergo client.
- [ ] **AC6** — No request for Ergo carries `temperature`, in client init or in completion arguments.
- [ ] **AC7** — Ergo requests carry `max_tokens >= 32768` (revised 2026-12-07; was 8192); other models' values are unchanged.
- [ ] **AC8** — `python -m benchmarks.coder_seat_compare` without `--live` runs with no network call
      and no model CLI, and scores the reference candidate as a full pass.
- [ ] **AC9** — Every candidate is scored by the same pinned tests, taken from a pristine copy the
      arm could not edit; candidate code runs only in a subprocess.
- [ ] **AC10** — The judge packet contains no arm name, model id or path; the label map is attached
      after the verdict; the judge is `claude-fable-5-2`, never agy or Gemini.
- [ ] **AC11** — An arm without usage data reports `None` for tokens and cost, never zero.
- [ ] **AC12** — `benchmarks/coder_seat_compare/results/report.md` and `results.json` from one `--live`
      run are committed, with the four candidates (or the stated reason an arm did not launch) and
      the Limits section of Module 5.
- [ ] **AC13** — The Ergo seat is in `_toolkit_templates/sdd-coder.yaml`, `examples/sdd-coder-mcp.yaml`
      and the wiki seat table, and absent from `complexity.strong_models`, **if and only if**
      `results.json` reports `deterministic_pass: true` for the `ergo` arm.
- [ ] **AC14** — When the seat ships, `aws.bedrock.json` prices `global.amazon.ergo-1.0` at $1.00 in /
      $3.00 out per 1M tokens, `catalog.py` lists the id, and `test_price_coverage.py` covers it.
- [ ] **AC15** — Every test in the Validation Contract passes; `ruff check` is clean on changed files.
- [ ] **AC16** — Documentation pages declared in §10 are updated (`parrot sdd techwiki check`).
- [ ] **AC17** — No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites
      and §7 External Dependencies.

---

## 6. Codebase Contract

### Verified Imports
```python
from parrot.clients.amazon.models import translate, AmazonModel, PUBLIC_TO_BEDROCK, REQUIRES_REGION_PREFIX
#   verified: packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py (run 2026-12-04)
from parrot.clients.amazon.nova.mantle import BedrockMantleClient      # verified: dispatchers/nova.py lazy import inside _create_mantle_client
from parrot.flows.dev_loop.models.nova import effective_max_tokens     # verified: dispatchers/nova.py:56
from parrot.observability.cost.calculator import CostCalculator        # verified: tests/sdd_scripts/test_price_coverage.py
```

### Existing Class Signatures
```python
# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py
_PREFIXABLE_NAMESPACES = ("anthropic.", "amazon.", "meta.")            # printed at run time
_REGION_PREFIXES = ("us.", "eu.", "apac.", "au.", "global.")           # printed at run time
def _is_bedrock_id(model_id: str) -> bool:                             # line 156
def _public_ids_for(bedrock_id: str) -> list[str]:                     # line 179
def _repair_unprefixed_id(model_id: str, region_prefix: str | None) -> str | None:   # line 196
#   branch (b): an exact base id whose public id is in REQUIRES_REGION_PREFIX gets the default prefix
# translate(model_id, region_prefix=None) — today: "global.amazon.ergo-1.0" passes through,
#   "ergo-1.0" is returned unchanged with a WARNING (unknown public id).

# packages/ai-parrot-client-amazon/src/parrot/clients/amazon/nova/mantle.py
class BedrockMantleClient:
    def __init__(self, api_key: str | None = None, base_url: str | None = None,
                 region: str | None = None, **kwargs):                 # line 114

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py
class NovaCodeDispatcher(LLMCodeDispatcher):                           # line 66
    def _create_mantle_client(self, llm: str, *, model_args: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:  # line 93
    @staticmethod
    def _resolve_bedrock_api_key() -> str:                             # reads conf.AWS_NOVA_API_KEY
    @staticmethod
    def _resolve_mantle_base_url() -> str:                             # line 162
    def _completion_args(self, profile: NovaCodeDispatchProfile, tools: List[Dict[str, Any]]) -> Dict[str, Any]:  # line 176

# packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py
class LLMCodeDispatcher:                                               # line 89
    async def dispatch(...)                                            # line 167 — parameters (unverified — check before use)

# packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py
MODEL_MAX_OUTPUT_TOKENS: dict[str, int]                                # line 51
def effective_max_tokens(model: str, requested: int, logger: logging.Logger) -> int:   # line 59
class NovaCodeDispatchProfile(LLMCodeDispatchProfile):                 # line 93
    model: str ; llm: str ; max_tokens: int = Field(default=4096, ge=256, le=32768)

# packages/ai-parrot/src/parrot/conf.py
AWS_NOVA_API_KEY                                                       # line 514
DEV_LOOP_NOVA_MANTLE_BASE_URL: str                                     # line 1254
DEV_LOOP_NOVA_MANTLE_REGION: str   # line 1257; falls back to BEDROCK_AWS_REGION / AWS_REGION_NAME / "us-east-1"

# packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py
def _classify(exc: Exception) -> str:                                  # "unavailable" | "error"
async def _probe_ask(client, model: str) -> None:                      # line 153
CONVERSE_MODELS = [ ... ]                                              # line 194
MANTLE_MODELS = [ ... ]                                                # line 243 — Ergo does NOT belong here
```

### Integration Points
| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `_resolve_base_url` | `BedrockMantleClient(base_url=…)` | constructor argument | `dispatchers/nova.py:140` |
| `bare_model_id` | `effective_max_tokens`, `_resolve_base_url`, `_completion_args` | function call | `models/nova.py:59` |
| `run_ergo_arm` | `LLMCodeDispatcher.dispatch` | method call | `dispatchers/llm.py:167` |
| `agy_argv` | agy CLI flags | same flags as `GoogleCodingDispatcher` | `dispatchers/google_coding.py:525` |
| `ArmRun.cost_usd` | `CostCalculator.cost_usd` | method call | `observability/cost/calculator.py:235` |

### Does NOT Exist (Anti-Hallucination)
- ~~any `ergo` id in the repository~~ — `grep -rni ergo-1` finds nothing before this feature.
- ~~Ergo on bedrock-mantle~~ — not in the Mantle model listing (us-east-1, us-west-2); never add it to `MANTLE_MODELS`.
- ~~`RUNTIME_OPENAI_MODELS`, `MODEL_MIN_OUTPUT_TOKENS`, `FIXED_TEMPERATURE_MODELS`, `bare_model_id`~~ — new in Module 3.
- ~~an endpoint / `base_url` field on `RosterSeat`~~ — the seat schema has none and gains none.
- ~~`dispatchers/llm_code.py`~~ — `LLMCodeDispatcher` lives in `dispatchers/llm.py`.
- ~~`benchmarks/coder_seat_compare`~~, ~~`tests/benchmarks/`~~ — new in Module 4.
- ~~a reference solution inside `benchmarks/sdd_lsp`~~ — its tasks ship checks only; it is not the benchmark task.
- ~~a `gpt-5.6-luna` seat in the shipped template~~ — it exists only in the operator-local roster.
- ~~a multi-model judge harness~~ — `grep -rln judge benchmarks/` finds none.

### Edit Sites (Blueprint Anchors)

Verified against: `4a20b23263`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `    "llama4-maverick-17b-instruct": "us",` | `models.py:83` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `    "nova-2-lite": "amazon.nova-2-lite-v1:0",` | `models.py:152` | 1 |
| `packages/ai-parrot-client-amazon/src/parrot/clients/amazon/models.py` | MODIFY | `    NOVA_2_LITE = "nova-2-lite"` | `models.py:402` | 1 |
| `packages/ai-parrot/tests/models/test_bedrock_models.py` | MODIFY | `class TestNewMapEntries:` | `test_bedrock_models.py:144` | 1 |
| `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | MODIFY | `async def _probe_ask(client, model: str) -> None:` | `test_bedrock_live_matrix.py:153` | 1 |
| `packages/ai-parrot/tests/clients/test_bedrock_live_matrix.py` | MODIFY | `    "nova-2-lite",` | `test_bedrock_live_matrix.py:217` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py` | MODIFY | `    "anthropic.claude-opus-5": 131_072,` | `models/nova.py:55` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/nova.py` | MODIFY | `    ceiling = MODEL_MAX_OUTPUT_TOKENS.get(model)` | `models/nova.py:80` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | MODIFY | `            for key in ("temperature", "max_tokens"):` | `dispatchers/nova.py:133` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | MODIFY | `            base_url=self._resolve_mantle_base_url(),` | `dispatchers/nova.py:140` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/nova.py` | MODIFY | `        if profile.temperature is not None:` | `dispatchers/nova.py:198` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_nova_dispatcher.py` | MODIFY | `class TestMantleClientFactory:` | `test_nova_dispatcher.py:90` | 1 |
| `packages/ai-parrot/tests/flows/dev_loop/test_nova_clamping.py` | MODIFY | `class TestClamping:` | `test_nova_clamping.py:18` | 1 |
| `benchmarks/coder_seat_compare/__init__.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/__main__.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/models.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/task.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/arms.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/score.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/judge.py` | CREATE | — | — | — |
| `benchmarks/coder_seat_compare/report.py` | CREATE | — | — | — |
| `tests/benchmarks/test_coder_seat_compare.py` | CREATE | — | — | — |
| `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml` | MODIFY | `        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}` | `sdd-coder.yaml:25` | 1 |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `        - {label: qwen,        kind: mcp,    backend: nova,          model: qwen.qwen3-coder-480b-a35b-instruct}` | `sdd-coder-mcp.yaml:64` | 1 |
| `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` | MODIFY | `\| \`qwen\` \| mcp \| \`nova\` \| \`qwen.qwen3-coder-480b-a35b-instruct\` \| — \|` | `sdd-coder-orchestrator.md:140` | 1 |
| `wiki/sdd-tooling/dev_loop/nova-backend.md` | MODIFY | (unverified — check before use; a new section is appended) | — | — |
| `packages/ai-parrot/src/parrot/observability/cost/pricing/aws.bedrock.json` | MODIFY | `    "qwen.qwen3-coder-480b-a35b-instruct": {` | `aws.bedrock.json:20` | 1 |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | MODIFY | `            "qwen.qwen3-coder-480b-a35b-v1:0",` | `catalog.py:357` | 1 |
| `tests/sdd_scripts/test_price_coverage.py` | MODIFY | `        ("aws.bedrock", "qwen.qwen3-coder-480b-a35b-instruct"),` | `test_price_coverage.py:71` | 1 |

The `results/` files of Module 5 are generated output, not edit sites.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow
- Model addition as in commit `4cc517feca`: table rows and the pinned test in one change.
- Seat addition is a template edit; `strong_models` is left alone.
- Billable tests sit behind the `real_llm` marker and `PARROT_TEST_REAL_LLM=1`, one list per surface.
- Benchmark conventions of `benchmarks/sdd_lsp`: the task is fixed before measurement, every arm
  gets identical checks, offline by default with an explicit `--live`, argv is never shell
  interpolated, and a missing trace is never counted as zero cost.
- Core must not import a provider module at module scope: keep the lazy import inside
  `_create_mantle_client`.
- `import parrot` changes the working directory (navconfig); the benchmark captures paths as
  absolute before importing it and passes `cwd=` explicitly to every subprocess.

### Known Risks / Gotchas
- **Breaking the other nova seats.** Selection is by bare model id, never by repointing the shared
  setting; AC5 tests a Mantle id and the Ergo id in one process.
- **HTTP 400 on temperature.** Measured: `temperature: 0.2` → "This model accepts 'temperature' only
  with the value 1." Dropped in both places it can enter (AC6).
- **Empty answers.** Ergo's reasoning is billed as output; AWS advises ≥ 8,192 tokens and documents
  an empty answer with stop reason `max_tokens` as the symptom. Measured: 8,192 was not enough for an edit
  turn in the benchmark (twice), 32,768 was. The floor (32,768) covers the default profile.
- **Quota reservation.** Each request reserves its full output limit against the account quota, so
  the seat stays near need — the floor is 32,768 (the seat profile's maximum), not the 131,072 ceiling.
- **Silent SKIP.** A wrong id is classified "unavailable" in the live matrix; Ergo probes are strict.
- **Multi-turn is unproven.** The only live evidence is one single-turn call with one tool over raw
  HTTP. Module 2 covers the client path; the benchmark's Ergo arm is the first real multi-turn run.
  If it fails, AC13 keeps the seat out.
- **Judge bias and unverified agy claims.** Provenance is stripped and candidates shuffled; executed
  checks come before any verdict; an arm's own report of success is never read.
- **One task is thin evidence.** The result is a go/no-go for a plain seat, not a ranking of models.
- **`agy` may refuse `--model gemini-4-hydrogen`** on this account (not run). The arm is then
  recorded as not launched, with the CLI's message, and the report says so.
- **`translate("amazon.ergo-1.0")`** is expected to gain the `global.` prefix through branch (b) of
  `_repair_unprefixed_id` once the rows exist. This was read, not run. If the test shows otherwise,
  stop and report rather than editing `translate()`.

### External Dependencies

Scoring requires Linux, Bubblewrap (`bwrap`), system CPython under `/usr`, and the
already-installed pytest runtime dependencies. No Python dependency is added.
`codex`, `agy` and `claude` are operator-installed CLIs used only by the `--live` run.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M3 | the runtime route takes its region from `DEV_LOOP_NOVA_MANTLE_REGION` | Ergo and the Mantle seats share one region | an operator needs them in different regions |
| M4 | arms are isolated by directory, not by a filesystem sandbox | a CLI arm could read the original `models.py` from the checkout | the comparison is used to rank models rather than as a go/no-go |
| M4 | one task, one repetition | no variance estimate | a second model needs the same comparison |

---

## Consequences

<!-- decision-audit: input_digest=sha256:66f25cc009256d3ed2b98e2c660f300ecddba5fcf4ad34425ba5d1a949dfadd7 evaluation_digest=sha256:73c1679077856505ca457748844144f9d3c1d6873e882c5a826c23d5d0d6af84 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/amazon-ergo-code-seat.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, skills, tools
- Unmapped tags: amazon-ergo, bedrock, benchmark, code-seat, sdd-coder
- Targets resolved: 0/0
- Impact complete: true
- Inventory complete: true
- Omitted ids: not recorded

```json
{
  "coverage": {
    "impact_complete": true,
    "inventory_complete": true,
    "omitted_ids": [],
    "subsystems": [
      "bots",
      "clients",
      "config",
      "dev-loop",
      "flows",
      "knowledge-graphindex",
      "knowledge-pageindex",
      "knowledge-wiki",
      "memory",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "amazon-ergo",
      "bedrock",
      "benchmark",
      "code-seat",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/amazon-ergo-code-seat.spec.md"
    }
  ],
  "evaluation_digest": "sha256:73c1679077856505ca457748844144f9d3c1d6873e882c5a826c23d5d0d6af84",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:66f25cc009256d3ed2b98e2c660f300ecddba5fcf4ad34425ba5d1a949dfadd7",
  "snapshot": {
    "approvals_digest": "6e5b5a5fb07d04ec7e7cdbf3afac1a634711ea195aa4061a8261bcf61b19992f",
    "config_digest": "sha256:a6bce9c0800713c30eaa78146ad0c06399f6ec0e9b083129e494abb6fd073343",
    "inventory": {
      "adr:doc:171b17ccd26bdbd2d71040746b22371a335d364d": "b22c79daae2a187f2091ea23449825e8769e2c07",
      "adr:doc:34394c36f5bf140678b8e17d43c3628e3d2c1440": "3fa15352d0e9ed972bd5de7ac1fd60e06906e60b",
      "adr:doc:666d8f740c695673063f76777db7b7b0e9d95a2e": "47f1bebe56724843f6c0981f67bbba72917b4b0b",
      "adr:doc:87781d348dff80cbfb25c253989a8940badd08d1": "49458f64f4bb614a9ff42750b53d9caa806f81a0",
      "adr:doc:89e808b78adee5c727e047ac239817bfd29e5cfe": "9feeb90ec52cb53395d978a3b946323a7b9072ab",
      "adr:doc:96dabb33251cd210186d7ab5c456ded102a4b025": "b537050f62f77a85b651af8c2595f4dc7fd4cebe",
      "adr:doc:c3c29b415ba46e730ee37c6fc520914a1905d022": "0cd9cc9f082b9d988da023e3886d310f8eed8eae",
      "adr:doc:c6b0e17a26d4b1ae2be8569a33db9a3aeedc0fbd": "804496ec336c99570df5502580ff980a38f56bfc",
      "adr:doc:e7c5ae770b06db3b35cdd4cba93001a58bfa7bef": "394f4656c71618a256427d81350fdc32335fa791"
    },
    "rules_version": 1,
    "structural_revision": "sha256:b11fe8e33d80455017c18de7c66615b790b28eae29c88d3cc6defc398db393fb",
    "taxonomy_digest": "65548b9a71329b13ab44f4904dff99814e1aac0da4bb2b58171a7201e3a9ba39"
  },
  "status": "pass"
}
```

## 8. Open Questions

- [x] Which model is "Amazon Fargo"? — *Resolved in proposal*: "es Amazon Ergo"; model card
  https://huggingface.co/Amazon-FMR/Ergo.
- [x] U1 — How should the Ergo seat reach bedrock-runtime? — *Resolved in proposal*: inside the `nova`
  backend; the dispatcher selects the endpoint per model and the seat stays
  `backend: nova, model: global.amazon.ergo-1.0`.
- [x] U2 — Which known-good code is the benchmark task? — *Resolved in proposal, then revised by the
  requester on 2026-12-04*: the proposal said "a task from `benchmarks/sdd_lsp`". Reading them showed
  they are 5–15-line changes with no reference solution, so there was no existing known-good code to
  compare. The requester chose `translate()` and its helpers in `clients/amazon/models.py`, checked by
  `test_bedrock_models.py`, with the repository's code as the reference candidate.
- [x] U3 — Which model is the second LLM candidate? — *Resolved in proposal*: `gpt-5.6-luna` on the
  `codex` backend ("si no es gpt-5.5 uno que esté en el roster, como GPT-5.6-luna").
- [ ] How does `LLMCodeDispatcher` treat an empty final answer that stopped on length — as output or
  as a failed attempt? Not read. If it is accepted as output, open a ledger issue; this feature does
  not change the loop. — *Owner: implementer of Module 3*
- [ ] Is `gpt-5.3-codex-spark` deprecated? No marker exists in the repository; out of scope here.
  — *Owner: Jesus Lara*

---

## Worktree Strategy

- **Isolation**: one feature worktree (`feat-FEAT-964-amazon-ergo-code-seat`); each task gets its own
  sub-worktree from the `sdd-coder` engine.
- **Module dependency graph**:
  - M2 → M1 (the Converse case uses the public id `ergo-1.0`).
  - M2 → M3 (the runtime test calls `_create_mantle_client` and `_completion_args` for Ergo).
  - M4 → M3 (`run_ergo_arm` needs the runtime route).
  - M5 → M1, M3, M4 (the live run).
  - M6 → M5 (gated on the report).
  - M1 and M3 have no edge between them and run concurrently; M4's offline parts can start with M3.
- **Shared files**: `packages/ai-parrot/tests/models/test_bedrock_models.py` is modified by M1 and
  read (never modified) by M4. No file is modified by two modules.
- **Exclusive resources**: M5 is `parallel: false` and host-only — it spends money and needs real
  credentials plus `codex`, `agy` and `claude`; a sandboxed worker cannot run it. M2's live tests are
  likewise run from the host.
- **Cross-feature dependencies**: none.

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (exploration doc status is `review`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/nova-backend.md` — update: the two surfaces of the `nova` backend
    (Mantle and bedrock-runtime OpenAI-compatible), which models go where, the temperature and
    output-floor rules for Ergo, and the line an operator adds to `.parrot/mcp-toolkits.yaml`.
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: the Ergo row in the seat table
    (only when AC13 ships the seat).
- **API modules**:
  - `parrot.flows.dev_loop.models.nova`
  - `parrot.flows.dev_loop.dispatchers.nova`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from the FEAT-964 proposal |
| 0.2 | 2026-12-07 | Claude Code (for Jesus Lara) | Default Ergo profile `us.`, not `global.` (rotated key) |
| 0.3 | 2026-12-07 | Claude Code (for Jesus Lara) | Ergo output floor 32,768; seat priced on the `us.` profile |
