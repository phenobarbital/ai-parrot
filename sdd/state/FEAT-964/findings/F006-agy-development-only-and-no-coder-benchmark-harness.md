---
id: F006
query_id: Q015, Q023
type: read + grep
intent: "Read the google_coding (agy) dispatcher head: how a model such as gemini-4-hydrogen is passed to the agy binary."
executed_at: 2026-12-04T11:45:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-006, FC-008]
---

# F006 — agy accepts gemini-4-hydrogen as a development backend and is banned as judge; no coder-comparison harness exists

## Summary

**[FC-006]** `GoogleCodingDispatcher` drives the `agy` CLI and appends `--model <profile.model>` unless the model is
`auto`, plus `--effort <profile.effort>` when set. The dev-loop catalog lists `gemini-4-hydrogen` among the
selectable `google_coding` models (default `auto`, env `DEV_LOOP_GOOGLE_CODING_MODEL`) with
`roles=("development",)`. The ban is role-scoped: `JUDGE_BACKENDS = ("claude-code", "codex", "mantle")` and
`PRIMARY_REVIEW_BACKENDS = ("claude-code", "codex")` exclude `gemini`/`google_coding`, and the comments say
both "remain fully supported DEVELOPMENT backends". So generating benchmark code with agy is allowed;
using agy/Gemini to *judge* the four candidates is not. The shipped sdd-coder roster has no `google_coding`
seat today (its `gemini` seat is `google-compat` / `gemini-3.6-flash`).

**[FC-008]** `benchmarks/` holds five harnesses (injection guardrail latency, pageindex embedding latency, multimodal
embedding, `tool_optimizations`, `sdd_lsp`). None asks several models for the same code and has a judge
rank the results; a grep for "judge" under `benchmarks/` and `scripts/` returns nothing relevant.
`benchmarks/sdd_lsp` is the closest: an offline-by-default pilot (`--live` required) that launches an
operator-provided seat CLI per attempt in an isolated directory, checks the result with a deterministic
per-task `check.py`, reads normalized usage from `trace.jsonl`, prices it from a `PriceBook`, and persists
a report. It already ships a `bedrock_mantle_seat.py` seat. Its acceptance is deterministic
(behaviour checks), not LLM-judged. The dev-loop judge panel (`JUDGE_BACKENDS`) reviews diffs for
pass/fail, it does not compare candidates. The 4-way comparison therefore has no existing home.

## Citations

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py`
  lines: 540-545
  symbol: `GoogleCodingDispatcher`
  excerpt: |
    540         if profile.model and profile.model != "auto":
    541             cmd.extend(["--model", profile.model])
    544         if profile.effort:
    545             cmd.extend(["--effort", profile.effort])
  cited_by: FC-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_coding.py`
  lines: 24-26
  symbol: `GoogleCodingDispatchProfile`
  excerpt: |
    24     model: str = "auto"
    26     effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None
  cited_by: FC-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 279-291
  symbol: `BACKENDS (google_coding entry)`
  excerpt: |
    280         id="google_coding",
    283         model_env="DEV_LOOP_GOOGLE_CODING_MODEL",
    284         default_model="auto",
    285         models=("auto", "gemini-3.8-flash", "gemini-4-hydrogen", "gemini-4-neon"),
    286         requires="`agy` CLI on $PATH, authenticated",
    287         roles=("development",),
  cited_by: FC-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 39-45
  symbol: `JUDGE_BACKENDS`
  excerpt: |
    41 # "gemini"/"google_coding" were removed with their review dispatchers:
    42 # the Gemini/agy family is banned from every reviewer role (see
    43 # ``JudgeBackend``'s own comment and CLAUDE.md). Both remain fully
    44 # supported DEVELOPMENT backends.
    45 JUDGE_BACKENDS: Tuple[str, ...] = ("claude-code", "codex", "mantle")
  cited_by: FC-006, FC-008

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 98-102
  symbol: `PRIMARY_REVIEW_BACKENDS`
  excerpt: |
    100 # as ``JUDGE_BACKENDS`` above — a banned reviewer is banned in every
    101 # review role, not just on the panel.
    102 PRIMARY_REVIEW_BACKENDS: Tuple[str, ...] = ("claude-code", "codex")
  cited_by: FC-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py`
  lines: 972-976
  symbol: `JudgeBackend`
  excerpt: |
    972 #: * ``"gemini"`` and ``"google_coding"`` (the ``agy`` CLI) are dev-agent
    973 #:   backends that are BANNED as reviewers. See ``CLAUDE.md``
    974 #:   ("Adversarial Second Opinion"): ``agy`` was withdrawn on 2026-09-01
    975 #:   after returning a fabricated review — an invented 188-test pytest
  cited_by: FC-006

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py`
  lines: 268-271
  symbol: `build_dispatcher (google_coding branch)`
  excerpt: |
    268     if spec.agent == "google_coding":
    269         dispatcher = GoogleCodingDispatcher(**common)
    270         profile = GoogleCodingDispatchProfile(model=spec.model or config_getter("DEV_LOOP_GOOGLE_CODING_MODEL", "auto"))
  cited_by: FC-006

- path: `benchmarks/sdd_lsp/runner.py`
  lines: 1-40
  symbol: `run_pilot`
  excerpt: |
    3 ``run_pilot`` never chooses a host/provider adapter or a price, never
    4 spends money itself, and never invents a provider SDK integration: it only
    5 launches the exact, operator-provided CLI ``argv`` from each arm's
    6 :class:`~benchmarks.sdd_lsp.models.SeatSpec`, in a fresh isolated directory
    7 per attempt, and normalizes whatever that seat reports back.
    27 - Normalized usage is read from ``trace.jsonl`` in the attempt directory,
  cited_by: FC-008

- path: `benchmarks/sdd_lsp/__main__.py`
  lines: 1-11
  symbol: `main`
  excerpt: |
    3 ``python -m benchmarks.sdd_lsp --manifest <path> --output-dir <dir>``
    4 validates the manifest and previews the planned attempt matrix WITHOUT
    5 ever launching a subprocess -- the runner
    7 ``--live`` is explicitly passed, alongside a complete manifest (spec §3
    9 A report produced without ``--live`` stays ``synthetic`` and cannot
  cited_by: FC-008

- path: `benchmarks/sdd_lsp/tasks.yaml`
  lines: 1-30
  symbol: `tasks`
  excerpt: |
    1 # FEAT-580 M5 -- the twelve fixed pilot tasks (spec §2 Evaluation contract,
    2 # §3 Module 5: "tasks are fixed before measurement").
    14 # - `acceptance_commands` are file-level checks run against the resulting
    15 #   worktree after an attempt, identical regardless of which arm produced
    28 schema_version: 1
    29 task_count: 12
  cited_by: FC-008

- path: `benchmarks/sdd_lsp/seats/bedrock_mantle_seat.py`
  lines: 1-1
  symbol: `bedrock_mantle_seat (module; existence only, not read)`
  excerpt: |
    (file listed by `ls benchmarks/sdd_lsp/seats`; contents not read in this lane)
  cited_by: FC-008

## Notes

<!-- from FC-006 -->
- The catalog `models=` tuple is a console pick-list; whether the installed `agy` (1.5.3, per operator
  notes) actually accepts `--model gemini-4-hydrogen` on this account is a live question, not answered by
  code. The dispatcher passes any string through.
- `effort` for `google_coding` profile accepts low|medium|high|xhigh|max; the template comment says
  `google_coding (low|medium|high)` — a small doc/code mismatch, out of scope.
- A fabricated-evidence history for agy means its generated code in the benchmark must be validated by
  executing tests, never by its own report.

<!-- from FC-008 -->
- Absence finding: no `benchmark|qualif` hit under `packages/ai-parrot/src/parrot/flows/dev_loop` names a
  coder-comparison harness (hits there were not enumerated beyond the file list for `benchmarks/`).
- `wiki/sdd-tooling/dev_loop/sdd-execution-optimizations.md` (lines 69-70) holds a per-seat table of
  wall-time and outcomes (`codex-spark`, `qwen`) — evidence that seat efficiency has so far been measured
  from real sdd-coder runs (telemetry), not from a controlled benchmark.
- Design-relevant constraints already in the repo for such a benchmark: tasks fixed before measurement,
  identical checks across arms, offline default with explicit `--live`, missing traces never counted as
  zero cost. A "thinking model evaluates the 4" step would be new; the judge must not be agy/Gemini
  (FC-006), and "the existing code" as a fourth candidate means the judge should be blind to provenance —
  neither is addressed by existing code.
- [cross-lane: type=wiki_query, intent=FEAT-580 LSP pilot spec — its evaluation contract and report schema, to judge reuse for a coder comparison]
- [cross-lane: type=git_log, intent=history of benchmarks/sdd_lsp/seats/bedrock_mantle_seat.py — which models it has been run with]
