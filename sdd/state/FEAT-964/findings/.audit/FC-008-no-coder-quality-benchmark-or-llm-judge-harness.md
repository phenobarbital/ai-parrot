---
id: FC-008
query_id: Q023
type: grep
intent: "Existing harness for comparing coder outputs or judging code with an LLM (feedback, review, benchmark scripts)."
executed_at: 2026-12-04T11:47:00Z
duration_ms: 0
parent_id: null
depth: 1
---

# FC-008 — No harness compares coder-seat code quality with an LLM judge; nearest reusable piece is the LSP pilot's seat runner

## Summary

`benchmarks/` holds five harnesses (injection guardrail latency, pageindex embedding latency, multimodal
embedding, `tool_optimizations`, `sdd_lsp`). None asks several models for the same code and has a judge
rank the results; a grep for "judge" under `benchmarks/` and `scripts/` returns nothing relevant.
`benchmarks/sdd_lsp` is the closest: an offline-by-default pilot (`--live` required) that launches an
operator-provided seat CLI per attempt in an isolated directory, checks the result with a deterministic
per-task `check.py`, reads normalized usage from `trace.jsonl`, prices it from a `PriceBook`, and persists
a report. It already ships a `bedrock_mantle_seat.py` seat. Its acceptance is deterministic
(behaviour checks), not LLM-judged. The dev-loop judge panel (`JUDGE_BACKENDS`) reviews diffs for
pass/fail, it does not compare candidates. The 4-way comparison therefore has no existing home.

## Citations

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

- path: `benchmarks/sdd_lsp/__main__.py`
  lines: 1-11
  symbol: `main`
  excerpt: |
    3 ``python -m benchmarks.sdd_lsp --manifest <path> --output-dir <dir>``
    4 validates the manifest and previews the planned attempt matrix WITHOUT
    5 ever launching a subprocess -- the runner
    7 ``--live`` is explicitly passed, alongside a complete manifest (spec §3
    9 A report produced without ``--live`` stays ``synthetic`` and cannot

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

- path: `benchmarks/sdd_lsp/seats/bedrock_mantle_seat.py`
  lines: 1-1
  symbol: `bedrock_mantle_seat (module; existence only, not read)`
  excerpt: |
    (file listed by `ls benchmarks/sdd_lsp/seats`; contents not read in this lane)

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py`
  lines: 45-45
  symbol: `JUDGE_BACKENDS`
  excerpt: |
    45 JUDGE_BACKENDS: Tuple[str, ...] = ("claude-code", "codex", "mantle")

## Notes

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
