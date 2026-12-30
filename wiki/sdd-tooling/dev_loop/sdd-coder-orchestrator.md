---
title: "sdd worker as orchestrator of parallel sdd coder seats (FEAT 549)"
---

# sdd-worker as orchestrator of parallel sdd-coder seats (FEAT-549)

## What it does

`sdd-worker` reads a feature's per-spec task index, computes dependency
waves (`depends_on`), and slices each wave into chunks of at most
`len(available_roster)` tasks. Inside a chunk, every task gets a **distinct**
model seat — never the same model twice in parallel — via a local MCP
server, `parrot-sdd-coder`, plus a native Claude Code sub-agent (`sdd-coder`,
Haiku) for the seat that has no MCP dispatcher. Each task runs in its own
git sub-worktree/branch; `sdd-worker` (Sonnet) consolidates every finished
attempt — clean-status check, file-fidelity check, then merge — and owns all
SDD state (the per-spec index, task moves, Completion Notes) throughout.
Coders never touch `sdd/`.

## Install

1. **Append** the `sdd-coder:` entry of `examples/sdd-coder-mcp.yaml` under the
   `toolkits:` key of `.parrot/mcp-toolkits.yaml` (git-ignored — operator-local).
   That file usually already holds other toolkits (`bounded-source`,
   `targeted-writer`, …), so **do not `cp` the example over it** — a copy
   replaces the whole file and silently drops every other toolkit you had
   configured. When `.parrot/mcp-toolkits.yaml` does not exist yet, and only
   then, a copy is safe:
   ```bash
   # File already exists — append just the toolkit entry (everything after `toolkits:`)
   sed -n '/^toolkits:/,$p' examples/sdd-coder-mcp.yaml | tail -n +2 \
     >> .parrot/mcp-toolkits.yaml

   # File does not exist yet — a copy is fine
   cp examples/sdd-coder-mcp.yaml .parrot/mcp-toolkits.yaml
   ```
   Either way, confirm with `parrot mcp-local --list --config
   .parrot/mcp-toolkits.yaml` that `sdd-coder` **and** every toolkit you had
   before are still listed.
2. Add an entry to `.mcp.json` (also git-ignored). Use **absolute** paths and
   an explicit `cwd`: MCP hosts start servers from their own working
   directory, so a relative `--config` resolves against the host's cwd, not
   the repository:
   ```json
   "parrot-sdd-coder": {
     "command": "/abs/path/to/repo/.venv/bin/parrot",
     "args": ["mcp-local", "sdd-coder",
              "--config", "/abs/path/to/repo/.parrot/mcp-toolkits.yaml"],
     "cwd": "/abs/path/to/repo"
   }
   ```
   Claude Code reads `.mcp.json` only at startup — restart it (and approve the
   project-scoped server) before `/mcp` will show `parrot-sdd-coder`.
   Claude Code then exposes the orchestration tools as
   `mcp__parrot-sdd-coder__coder_plan` … `mcp__parrot-sdd-coder__coder_cleanup`.
3. Credentials (none live in the yaml — see `examples/sdd-coder-mcp.yaml`'s
   own header comment):
   - `nova` (Qwen3-Coder on Bedrock Mantle): `BEDROCK_MANTLE_API_KEY` or
     `AWS_NOVA_API_KEY`.
   - `google-compat` (Gemini via Google's OpenAI-compatible endpoint):
     `GEMINI_API_KEY` or `GOOGLE_API_KEY`. **Both are read via `navconfig`
     from `env/.env` — they are NOT read from `os.environ` directly.** If
     you export them as plain shell env vars but never put them in
     `env/.env`, the seat is dropped as unavailable.
   - `codex` (GPT-5.6 models): the `codex` CLI's own login; the probe
     only checks the binary is on `PATH`.
   - `haiku` (native seat): no credentials — a Claude Code sub-agent
     (`.claude/agents/sdd-coder.md`), never an MCP dispatch.
4. `parrot mcp-local --list` should show `sdd-coder` among the servable
   toolkits.

## Utility seat and candidate recording (FEAT-1048)

The worker records each non-code action it performs locally, and it may hand one closed operation to a
cheap MCP seat. The worker keeps every decision. Merge, retries, validation verdicts and closeout stay with
the worker and the engine. Only the `parrot-sdd-coder` MCP server exposes these tools. Native seats, including
native Haiku, never receive a utility operation.

### Rollout

- **Candidate recording** (`coder_record_candidate`) is candidate-only. It appends metadata to the shared ledger
  and makes no provider or model call.
- **Validation-log condensation** (`coder_condense_validation`) is the only operation that may call a model. No
  other operation ships until recorded evidence from two or three real features justifies a separate spec.
- The worker instructions (`.claude/agents/sdd-worker.md` and its packaged and copied variants) name the same two
  tools and the same rules.

### The two public tools

| Tool | Signature | Effect |
|---|---|---|
| `coder_record_candidate` | `(feature, worktree, execution_id, action_id, action, origin)` where `origin` is `"self"` or `"fallback"` | Appends one validated candidate. No model call. |
| `coder_condense_validation` | `(feature, worktree, execution_id, action_id, bg_handle)` | At most one bounded model call. Returns checked text, or a fallback reason. |

Both return the standard `CoderResult` envelope. Scoped skips return `status=ok` with `outcome=fallback`.
Ownership and schema failures use the error envelope.

**Identity and scope**

- `execution_id` must be the execution that owns the feature and worktree. Foreign or unknown executions fail with
  `execution_not_found` or `execution_scope_mismatch`.
- `action_id` is one worker-generated UUID per action. The engine canonicalizes it to lowercase hyphenated form.
- The stored feature is the one the execution is bound to, not the caller's spelling.
- `action` is a short slug that names the action. It must match `^[a-z][a-z0-9_]{0,47}$`. Descriptions are refused,
  and the field never dispatches work.
- Extra fields are rejected. A caller cannot supply a prompt, model, tools, paths or log text.
- `bg_handle` must be the handle returned by a finished `coder_run_validation` owned by the same execution. An
  unknown handle fails with `background_not_found`, and a foreign one with `background_scope_mismatch`.

**Candidate replay**

- An identical retry returns the first receipt and writes no new event.
- Reusing an `action_id` with different content fails with `observation_conflict`.
- A ledger read or append failure fails with `evidence_persistence_failed`. It is never reported as an empty report.
- A recording failure warns the operator and never blocks feature completion. That is worker policy.

### Input and output limits

- **Log size.** The decoded log must hold 8,000 to 64,000 Unicode characters, inclusive. The count is taken before
  redaction. Smaller logs return `log_too_small`, larger ones `log_too_large`. Nothing is truncated, and the read
  never loads more than the accepted size plus one chunk.
- **Log identity.** The engine reads only the registered log file of the finished handle, confined to the evidence
  root. A missing, unfinished or unregistered log, or a SHA-256 mismatch against the registration, returns
  `log_unavailable`. Invalid UTF-8 returns `unsafe_input`.
- **Model call.** One attempt, with a 30-second deadline. The call uses `max_tokens=1500`, `temperature=0`,
  `history=None` and `use_tools=False`. Provider retries and model fallback are disabled.
- **Output.** Non-empty plain text of at most 4,000 characters, with exactly one each of `Result:`, `Failures:` and
  `Evidence:`, in that order.

### Exact MCP identity and admission

The engine picks the first seat in roster order that passes every check:

- `kind` is `mcp`, with an exact `backend` and `model`.
- The `(backend, model)` pair matches a configured `cheap_models` identity. See
  [Seat configuration](#seat-configuration) and the cheap-tier notes in [Complexity Routing](#complexity-routing-feat-561).
- The existing roster probe reports the seat available, with no fallback and the same model. The utility call does not
  run a new probe.
- The seat is dispatchable and not busy. Admission is non-blocking, and the seat is released in cleanup without
  creating a coder delivery.

Native seats, substituted identities, suspended seats and busy seats are skipped. When no seat qualifies, the call
returns `unavailable`. The worker then does the work locally.

### Budget gate and cost comparison

Before any paid request, the engine requires a measured baseline at
`<main checkout>/.parrot/utility-baselines/<FEAT-ID>.json`. Workers cannot write that path. The host operator
produces it from the main checkout:

```bash
python scripts/sdd/token_audit.py baseline FEAT-1048 --comparable \
  --baseline <session-id>,<from>,<to> \
  --overhead <session-id>,<from>,<to> \
  --fallback <session-id>,<from>,<to>
```

- Each window is `<session-id>,<from>,<to>` with ISO timestamps that carry an offset. The script reads only the
  worker's main transcript, never subagent transcripts. Without `--comparable` it refuses, and it writes nothing if
  any model has no price.
- `baseline` is the worker's local work that delegation avoids. `overhead` is the worker's cost of delegating one
  action. `fallback` is the full local work after a failed call.
- Stored costs are not trusted. The engine reprices every row when it reads the file.

The gate works as follows:

- The **allowance** is the priced `baseline`.
- Each paid attempt **reserves its worst case**: the request at one token per UTF-8 byte plus 1,024 margin tokens of
  input, 1,500 output tokens at the seat's price, plus the priced `overhead` and `fallback`.
- Reservations accumulate per feature across every accepted attempt. Actual usage does not release them. When the
  next reservation would exceed the allowance, the call returns `budget_unverified` and sends nothing.
- Only the `nova`, `google-compat` and `zai` backends can serve a utility call; the `nvidia` client retries on its
  own, so it is skipped. A missing baseline, a non-comparable
  baseline, an unpriced backend, a missing token count or an unpriced rate also returns `budget_unverified`.

To compare cost for a feature:

1. Read the worker's Sonnet input, output and cache tokens with `python scripts/sdd/token_audit.py feature FEAT-<n> --main-only`,
   which leaves coder subagents out.
   Use `python scripts/sdd/token_audit.py features` for the spend across features.
2. Read `utility_calls` from the feedback report, described below. Each row shows the known token sums and the
   count of calls whose tokens are missing.
3. Add the worker spend to the utility-call spend to get combined spend. Compare that total with the baseline.

If any `*_missing` count is above zero, the combined figure is incomplete, and a savings claim is invalid. Report
delegation overhead separately from the worker's own tokens.

### Fallback procedure

The worker keeps one attempt, with no retry. Each action has one `action_id`. Condensation is never retried, because
a paid retry after a failed call cannot be assumed cost-neutral.

- **`outcome=ok`.** Use `text` only as a reading aid. The original log, outcome and exit code remain the evidence.
- **`outcome=fallback`, or a tool error.** The worker reads the log itself, once. It then calls
  `coder_record_candidate(feature, worktree, execution_id, action_id, "condense_validation_log", origin="fallback")`
  with the same `action_id`. The candidate and the call are separate records that share an action key.
- **No MCP server.** The worker does the work locally and discloses the missing measurements.

| Reason | Meaning |
|---|---|
| `log_unavailable` | The validation is unfinished, has no registered log, or fails the hash check. |
| `log_too_small` / `log_too_large` | The log is under 8,000 or over 64,000 characters. |
| `unsafe_input` | Blank text, control characters, key material, URL credentials or a critical injection match. Refused before provider access. |
| `unavailable` | No free, healthy, exact cheap MCP seat was admitted. |
| `budget_unverified` | No comparable baseline, an unpriced backend, or an exhausted allowance. |
| `timeout` | The 30-second deadline passed. |
| `provider_error` | The provider raised an error, or the call was cancelled. |
| `invalid_output` | Output failed the shape, reference, safety or exit-status checks. |
| `already_started` | The action already has a receipt. Nothing is sent. |

Every skip except `already_started` persists a terminal `utility_call` receipt, including preflight skips. A
`started` receipt with no terminal receipt means the outcome is unknown. It never authorizes another paid call. If
persistence fails, the tool surfaces `evidence_persistence_failed`, and the worker does the work locally.

### Privacy and redaction

The worker never reads the log for the model and never resends it. The engine reads the registered log itself.

- **Before the call**, the engine applies `redact_text` from `parrot.security.redaction`, which also masks bare provider tokens. It then refuses blank text,
  control characters, private-key blocks, URL credentials, bare provider tokens and critical prompt-injection
  matches. The refusal reason is `unsafe_input`. The log is framed as inert data between `VALIDATION_LOG` markers.
- **After the call**, the output is refused as `invalid_output` when it contains key material, URL credentials or
  bare tokens, when a high or critical injection match appears, or when a referenced test ID or count does not occur
  in the log. The output is also refused when it has no evidence reference, or when its summary contradicts the
  authoritative exit status. A successful exit with a failure claim is refused, and so is a failed exit with a
  success-only claim.
- **Recorded data** holds only the identifiers, the action slug, the bounded reason and the token counts. Candidate
  fields, receipts, traces and exceptions never carry log text.

Generated text is never parsed as evidence or as control flow. The original validation result stays authoritative
for every verdict.

### Reading the feedback report

`coder_feedback_report(feature, worktree)` is repository-wide. It is read-only and never starts or resumes an
execution. The report keeps the existing review rows and the limitation text. It adds two lists:

- **`utility_candidates`**: `action`, `self_count`, `fallback_count` and `distinct_feature_count`. Sorted by total
  record count, descending, then by action name.
- **`utility_calls`**: `operation`, `model`, `outcome`, `reason`, `count`, `input_tokens_known`,
  `input_tokens_missing`, `output_tokens_known` and `output_tokens_missing`. Sorted by count, descending, then by
  operation, model (missing values last), outcome and reason. Started receipts never count.

Both lists come from a fresh replay of the shared ledger on each call. Nothing is cached. After you update the
package, restart the local MCP server so the tools are exposed.

### Before expansion

Keep the rollout at condensation only until these steps are complete:

1. Observe one real local fallback: a `fallback` candidate that shares its `action_id` with a terminal fallback
   `utility_call`.
2. Measure two or three real features, each with its own comparable baseline file.
3. Review the frequencies in `utility_candidates` and the spend in `token_audit.py features`.

The counts are descriptive. Small samples do not establish savings, so any operation beyond condensation needs its
own specification.

## The roster

### Per-delivery correction feedback

At each coder handoff, the worker records confirmed code-review defects with
`coder_record_feedback`, including corrections it fixed immediately. Sources
are reviewed `fix(...) TASK-N review fixes` commits or verified review findings;
engine lint/autofixes are excluded. Repo-wide facts belong in conventions or
the task's Codebase Contract, not in one model's feedback. Model-specific
behavior defects carry task/attempt/backend/actual-model attribution, a stable
pattern slug, evidence, required correction, and regression verification.

The engine validates attribution against issued attempts. Native preparation
returns its model and unique attempt ID; MCP attribution uses `resolved_model`
when available. Feedback recording after a server restart cannot authenticate
old attempts: retain those records as NOT recorded in the Completion Note.
Already persisted feedback remains available across restarts and worktrees.

The shared SDD ledger stores these as `insight.recorded` events in the
`coder_feedback` category. They never become open work or merge blockers.
Replay deduplicates by backend/model/task/attempt/pattern, counts occurrences
in the active window, and ranks matching files/components before other lessons
from that model. Every MCP attempt (including retries) refreshes its brief;
the worker forwards `coder_prepare_native.coder_feedback` into the native prompt.

Configure `kwargs.feedback` alongside `kwargs.roster`:

```yaml
feedback:
  enabled: true
  max_tokens: 1800
  max_age_days: 90
```

Expired patterns stop being injected but remain durable. A new confirmed
occurrence reactivates the pattern; repeating a recording call does not.
Token budgets use the wiki's estimator, not a provider-specific tokenizer.
Retrieval failures produce an explicit unavailable notice. Use explicit model
names: unknown defaults cannot retrieve personal history, and dispatchers that
internally switch models may receive context for the configured model. Such
attempts are excluded from the known-exposure comparison.

After EVERY completed handoff review, call `coder_record_review` with identity,
`review_evidence`, and `fix_commits` (full SHAs, or `[]` for a clean delivery).
The engine verifies reachable `fix(...) TASK-N review fixes` commit subjects
and attaches observed feedback exposure. Count reviewer fixes for both repo
and model defects; do not count lint commits. Re-recording a completed review
updates its measurement without double-counting the attempt or commit.

`coder_feedback_report` reports correction commits per reviewed task by
backend/model and exposure, with sample sizes and mean injected tokens.
`feedback.enabled: false` supports collecting a baseline while still recording
reviews and lessons. Missing historical reviews are not inferred as zero fixes.
Comparison is descriptive: task difficulty can differ between cohorts, so
the report alone does not prove feedback caused an improvement. The worker's
review evidence remains the authority for completeness and defect attribution.

Restart the local MCP server to expose the three feedback/review tools after
updating the package. No model calls or model-weight changes are involved.

### Seat configuration

The roster is pure configuration (`kwargs.roster` in the yaml) — no model
id, backend, or provider key appears in Python or in either the
`sdd-worker`/`sdd-coder` prompts:

| label | kind | backend | model | fallback_model | role |
|---|---|---|---|---|---|
| `qwen` | mcp | `nova` | `qwen.qwen3-coder-next` | — | plain |
| `ergo` | mcp | `nova` | `us.amazon.ergo-1.0` | — | plain |
| `minimax` | mcp | `nova` | `minimax.minimax-m2.5` | — | plain |
| `gemini` | mcp | `google-compat` | `gemini-3.6-flash` | — | plain |
| `gpt-5.6-terra` | mcp | `codex` | `gpt-5.6-terra` | — | plain |
| `haiku` | native | — | `haiku` | — | plain |
| `sonnet` | native | — | `sonnet` | — | plain |
| `gpt-5.6-sol` | mcp | `codex` | `gpt-5.6-sol` | — | strong |
| `kimi-k3` | mcp | `nova` | `us.moonshotai.kimi-k3` | — | strong |
| `opus` | native | — | `opus` | — | strong |

`ergo` (Amazon Ergo 1.0) is a plain seat, never in `complexity.strong_models`. It qualified in the
FEAT-964 comparison with a 32,768-token output budget; see the
[comparison report](https://github.com/phenobarbital/ai-parrot/blob/2d4e890f3bb0f1f27c1c22a15852485024e8f2d3/benchmarks/coder_seat_compare/results/report.md) and
[nova-backend.md § Two surfaces](nova-backend.md#two-surfaces-bedrock-mantle-and-bedrock-runtime-feat-964).

A **probe** runs on the very first tool call (`coder_plan` — there is no
server startup hook to run it earlier) and decides which seats are actually
usable right now: missing credentials/CLI drop an `mcp` seat with a
`reason`; a native seat is always available. When a seat's primary `model`
is rejected by an optional smoke check, its `fallback_model` is tried next
and the switch is reported (`fallback_used=True`). Dropped seats are never
silently skipped — `coder_plan`'s response lists every seat with its
availability and reason, and `sdd-worker` prints it.

### Measured bands and ceiling overrides

FEAT-1047 adds cheap-tier seats to the roster. A cheap seat is one whose
exact `(backend, model)` pair matches a configured `cheap_models` entry in
the `complexity` block of the YAML. The code default is `cheap_max_points: 0`
(cheap seats only for fully measured standard-zero tasks); the shipped template sets `cheap_max_points: 1`,
which also admits a one-point standard task with no two-point component, such as a narrow documentation task.
An explicit `max_points` on a cheap identity overrides the global ceiling,
including an explicit zero — the per-entry value wins even when the global
ceiling rises.

**Band calculation** (see `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py`, `eligible_seats`):

| Assessment | Band | Allowed initial seats | Preference |
|---|---|---|---|
| No cheap policy | `null` | Existing behavior | None |
| Complex or unknown | `null` | Strong only | None |
| Standard, all scored metrics ok or not_applicable, zero | `trivial` | Plain and cheap | Cheap |
| Standard, positive, every component below two and at least one configured ceiling admits | `cheap_eligible` | Plain plus individually qualifying cheap | None |
| Other measured standard | `plain_only` | Plain only | None |

A known hard limit can still yield `complex`. Missing or unknown scored
evidence cannot yield `trivial`. Reject inconsistent cached standard evidence
and reassess. Keep expert-tier selection separate from task scoring.

**Example cheap configuration** (from `packages/ai-parrot/src/parrot/mcp/_toolkit_templates/sdd-coder.yaml:50`):

```yaml
complexity:
  cheap_max_points: 1
  cheap_models:
    - {canonical_model: qwen, backend: nova, model: qwen.qwen3-coder-next}
    - {canonical_model: minimax, backend: nova, model: minimax.minimax-m2.5}
    - {canonical_model: haiku, backend: native, model: haiku}
  strong_models:
    - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
    - {canonical_model: kimi-k3, backend: nova, model: us.moonshotai.kimi-k3}
    - {canonical_model: opus-4, backend: native, model: opus}
```

Without a cheap policy (`cheap_models` empty) no band is derived and routing behaves as before. A policy
with a cheap identity that has no available seat, or a roster with only cheap non-strong seats, is reported in
`roster_warnings`.

**Analyzer invocation**:

```bash
python scripts/analyze_sdd_coder_usage.py --root artifacts/logs/sdd-coder-usage
```

### Retry examples and exhaustion

A cheap-enabled standard task climbs `cheap → plain → strong`, at most three launches. It advances on a dispatch
error, empty delivery or timeout, and skips a missing plain rung. Seats are tried MCP first, then native.

| Situation | What happens |
|---|---|
| Cheap attempt leaves nothing behind (error, timeout, empty) | Next rung: plain, then strong |
| Validation red on the first attempt | One repair on the same seat, counted within the three launches |
| Rejected attempt left work behind (validation red, undeclared files) | Held for review; no other seat replaces it |
| Planned seat busy | A free eligible seat of the same kind; else one of the other kind (`seat_reassigned`) |
| Plain capacity busy or missing after a cheap failure | Skip to strong |
| Seat missing or suspended | Never selected |
| Three launches spent | `failed`, `retry budget exhausted` |

Complex and unknown tasks only ever use strong seats.

**Who decides.** The engine picks the rung and enforces the cap. The worker launches native coders, records
`coder_record_native_observation` on dispatch and finish, and after a verified native failure calls
`coder_retry_native` once:

- `retry_native`: dispatch the returned preparation.
- `retry_dispatched`: `coder_wait` on `job_id`.
- `failed`: terminal.
- Error `same_seat_repair_pending`: call `coder_prepare_native` again.
- Error `seat_reassigned`: dispatch the listed tasks with the other call.

### Reading first-attempt success and sample gaps

`success_by_score` (`scripts/analyze_sdd_coder_usage.py`) counts first dispatches only, failures included.

- **Trivial KPI**: cheap first attempts with outcome `merged`, over all settled trivial first attempts.
- **Reported separately**: incomplete (no outcome), unscored and legacy rows.
- **Proposed ceiling**: for each cheap identity, the highest contiguous score from zero with at least 12 settled
  first attempts per score, no two-point component, and success no lower than at zero points.

The report never writes configuration. An operator raises `cheap_max_points` (or a per-model `max_points`) by hand.

## The loop

`sdd-worker`'s "## Orchestrator Loop (FEAT-549)" section runs, per wave. Every
step below carries the SAME `execution_id` — one UUID generated once per
worker invocation and reused across every chunk, retry, native agent, review
and cleanup call (see "Execution lifecycle and suspension policy" below):

0. **Begin execution.** Generate one UUID and call `coder_begin_execution(feature,
   worktree, execution_id)` before any plan or probe — it reads durable
   suspension history and applies recent exclusions first. If the tool is
   unavailable or returns an error, fall back to the sequential loop.
1. `coder_plan(feature, worktree, execution_id)`. Print the plan: roster
   availability (including any excluded/suspended models with their reason and
   remaining cooldown), one line per chunk (task → seat), `blocked` ids, and
   every orphan branch.
2. Dispatch the **first** chunk in **one message**: `coder_run_chunk(...,
   execution_id)` for every non-native task id, and — for each `native: true`
   task — `coder_prepare_native(task_id, execution_id)` followed by
   `Agent(subagent_type="sdd-coder", model="haiku", …)` in the same message.
   This is the only way the native seat actually runs in parallel with the
   MCP seats.
3. Poll `coder_wait(job_id, timeout_seconds=90)` until `state != "running"`.
   `timeout_seconds` is clamped to **300 s** server-side regardless of what
   is requested — a timeout never leaves a job unresolved: it simply
   returns the current `"running"` snapshot, and jobs persist until
   `coder_cleanup` runs. The 90-second client poll leaves margin below Claude
   Code's 120-second foreground MCP-call limit. Do not pair `coder_wait` with
   `coder_status` in the same message: the server now runs every `tools/call`
   as its own task (a read-only call is never queued behind a wait or a merge),
   so the second call is not blocked — it is simply a wasted poll.

   **Why the server is concurrent.** Until this change the stdio server awaited
   each request inline, so one handler stuck in an unbounded `git`/`ruff` child
   or waiting on the merge lock pinned every later call, and Claude Code's
   30-minute stdio idle timeout (`CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT`) then
   killed them one by one — "the engine is unresponsive, even `coder_status`".
   Three guards close that: `tools/call` handlers are independent tasks and a
   host `notifications/cancelled` cancels the matching one; every engine-owned
   subprocess runs through `parrot.flows.dev_loop.procs.run_bounded` (own
   process group, `stdin=DEVNULL`, a wall-clock cap, headless `git_env()`); and
   `coder_merge` waits at most `MERGE_LOCK_TIMEOUT_S` for the feature-worktree
   merge lock before failing with `merge_busy` (retry later) instead of hanging.
4. Consolidate every task by outcome (see below), running acceptance
   criteria for every `merged` task before recording it. A `not_dispatched`
   task stays pending (never treated as completed); a `plan_stale` task is
   replanned without consuming an attempt. Report a confirmed native failure
   or critical review defect via `coder_suspend_model(execution_id, attempt_uid,
   reason, evidence_ref)` — this never means a live native child stopped.
5. `coder_cleanup(keep_conflicted=true, execution_id)`, then repeat from step 1
   until the plan's `chunks` and `pending` are both empty. An empty `chunks`
   list with pending tasks remaining is never completion.
6. **End execution.** Call `coder_end_execution(execution_id)` only once
   admitted work has settled and persistence succeeds (refuses with
   `execution_busy` otherwise). Then continue to "## Completion": code
   review, push, and the summary — extended with a per-model table for this
   feature.

### Inspection and compact projection (FEAT-584)

Prefer `coder_task_context` and `coder_delivery_report` for known task/delivery chains. For genuinely independent source queries, use one bounded-source `source_inspect_batch` call (at most eight operations, concurrency four); it is read-only and never a shell escape.

`coder_plan`, `coder_wait`, and `coder_status` retain `response_mode="full"` as their public default. The worker may explicitly request `"compact"`, but must recover mandatory evidence/pages with `coder_read_artifact` before dispatch, validation, merge, or acceptance. Compact output never changes routing, coverage, ownership, retry, fidelity, or the 90-second client poll.

The durable evidence store behind `compact` views, `coder_read_artifact`, `coder_record_native_observation` and review checkpoints is **always bound** — it does not depend on `DEV_LOOP_CODER_TELEMETRY`. Its root is `SDD_CODER_TELEMETRY_DIR` when set, otherwise `<main checkout>/artifacts/logs/sdd-coder-usage` derived via git; an explicit root that is relative or lands under the worktree base still fails engine construction. Only when no root can be derived at all does the engine start without a store and log a warning, and every dependent call then reports `evidence_persistence_failed`.

### Review boundary and compaction (FEAT-584)

After settlement: persist checkpoint; request at most one supported between-turn compaction; record its actual receipt; reload/validate the checkpoint; start a fresh independent reviewer. Do not compact per task/tool, inside a tool call, while work is live, or by invoking `/compact` through Bash.

`pre_review_compaction="auto"` is a policy request, not a host/context capability assertion. Record `skipped`, `unsupported`, `failed`, or unsettled `in_progress` explicitly; never blindly retry an unsettled receipt. Check installation diagnostics against the actual worktree, but never treat them as a capability handshake. Parent compaction is not evidence of native-child compaction.

The [SDD execution optimization](sdd-execution-optimization.md) guide records the current no-default decision. API defaults and host limits above remain unchanged until the concrete host driver, real receipt/review continuation, and controlled pilot provide sufficient evidence.

## Outcomes

| Outcome | Meaning | `sdd-worker` does |
|---|---|---|
| `merged` | Clean merge, fidelity passed | Run the task's acceptance criteria in this worktree, then step (g) with a Completion Note ending `Seat: … Backend: … Model: … Attempts: … Duration: … Tokens: …` from `attempts[*]` |
| `merge_conflict` | Content conflict against the feature branch | Resolve manually in this worktree, commit, call `coder_merge` again |
| `engine_busy` (error) | Another state-changing `coder_*` call held the toolkit's exclusive slot for more than 300 s (read-only calls never take it) | Retry the call once the other one returns |
| `merge_busy` (error) | Another consolidation held the feature-worktree merge lock for more than `MERGE_LOCK_TIMEOUT_S` (120 s) | Let the running job settle (`coder_wait`), then call `coder_merge` again |
| `fidelity_violation` | The coder touched orchestrator-owned SDD state (`sdd/tasks/`, `sdd/ledger/` — even if the task declares it) or a file not on its task's list, **or** its diff adds a banned import (`diagnostics` starts with `BannedImport:`) | The delivery is captured and held (see Recovery and review); review it with `coder_recovery_report` / `coder_resolve_recovery` — never merged by hand |
| `failed` | Both attempts (assigned seat, then a different seat) errored | Inspect any held delivery first (`coder_recovery_report`); attempt 3 is `sdd-worker`'s only after the recovery decision is recorded |
| `failed` + `diagnostics` starting `empty_delivery:` | The seat produced **no file change** (no commit, nothing in the tree, no declared file under an ignored path). On the MCP path the engine already ran the retry ladder (an empty attempt is a failed attempt, retried on another seat); from `coder_merge` (native path) the branch was not merged | Treat as `failed`: attempt 3 is `sdd-worker`'s, or re-dispatch once via `coder_run_chunk` when the classification is `standard` |
| `not_dispatched` | The task lost its seat (suspended/exhausted) before admission | Task stays pending — no synthetic attempt is recorded; replan or fall back |
| `plan_stale` | The cached plan's pool generation moved on since it was computed | Replan; the rejection does not consume an attempt |
| `invalid_task_contract` | The task's declared file list is invalid (prose-only, protected paths, absolute paths, globs, traversal, or missing backticked targets) | Rejected before any seat allocation; no attempt is charged; fix the task file and replan |
| `recovery_review_required` (error) | A held delivery has no recorded decision, or the report was not read to the last page | Read every page of `coder_recovery_report`, then `coder_resolve_recovery` |

Every task gets at most two coder attempts before `sdd-worker` takes over —
a task is never permanently orphaned.

## Recovery and review (FEAT-1039)

A rejected delivery is never discarded silently. When an attempt is rejected (`fidelity_violation`, a failed
task-tier validation, or an unaccepted failure) the engine first **captures a private, durable snapshot** of
everything the seat left behind and **holds** the attempt. A held attempt keeps its branch and sub-worktree
through `coder_cleanup` (whatever `keep_conflicted` says) and blocks `coder_end_execution` until an operator
reviews it. Only a *verified-empty* failure (nothing in any layer) is released and retried as before.

### Valid task declarations (contract admission)

Before any seat is allocated, `coder_plan`, `coder_run_chunk`, `coder_prepare_native`, the MCP retry path and
`coder_merge` read the task's `Files to Create / Modify` table. A declaration is rejected with
`invalid_task_contract` (no attempt is charged) when it is prose-only or lists no backticked targets, names an
absolute path, a glob, a traversal (`..`), a `.git` path or another protected path (`sdd/tasks/`, `sdd/ledger/`).
Fix the task file, then replan.

### What is captured

Credential-like paths are excluded from tracked patches as well as untracked files. A detected rename
involving a credential path excludes both names. An incomplete snapshot keeps the original on hold.

Each layer is stored separately so nothing is lost to a commit-only view:

| Layer | Meaning |
|---|---|
| `committed` | Commits made after the fork point |
| `staged` | Index versus HEAD |
| `unstaged` | Working tree versus index |
| `untracked` | Files unknown to Git |
| `ignored` | Declared deliverables that Git ignores |

Blobs are content-addressed under `<durable store>/recovery/<attempt_uid>/` (the evidence root, not the
sub-worktree). Unsafe items (symlinks, credential-like names, `.git`, special files) are listed as *excluded*
rather than copied, and a partial capture keeps the hold with `recovery_state="capture_failed"` and the original
work untouched; the call returns `recovery_capture_failed`. A `TaskResult` carries `recovery_state`
(`empty` | `captured` | `capture_failed`), `attempt_uid` and `snapshot_digest`.

### Review tools

Both tools take `feature`, `worktree`, `task_id`, `execution_id` and `attempt_uid`.

**`coder_recovery_report`** (read-only) returns one bounded, redacted page of the snapshot:
`attempt_uid`, `snapshot_digest`, `revision`, `complete_snapshot`, `total_items`, `page_start`, `items`,
`cursor`, `report_ref` and the stored `decision`. Pass the returned `cursor` back until it is `null`. The
`report_ref` is empty until **every page has been read** — page coverage is the proof of review.

**`coder_resolve_recovery`** (exclusive) records one decision. `resolution` fields:

```json
{
  "report_ref": "<from the last report page>",
  "snapshot_digest": "<same digest>",
  "revision": 1,
  "request_id": "rec-6538-001",
  "decision": "salvage",
  "reason": "untracked tests are in scope",
  "review_evidence": "read all pages; test_x.py matches the declared target",
  "paths": [
    {"path": "tests/test_x.py", "layer": "untracked", "action": "reuse", "reason": "declared test"},
    {"path": "src/other.py", "layer": "unstaged", "action": "exclude", "reason": "not in the task table"}
  ]
}
```

Choose one decision and record the reason, diagnostics and remaining corrections in `review_evidence`.

- `adopt` requires all changes to pass the current task contract.
- `salvage` selects individual safe versions. The legacy `reuse` value is also accepted.
- `repair` sends the reviewed subset to the original eligible seat.
- `redispatch` requires a different eligible seat. Explain why repair was unsuitable.
- `discard` requires evidence that nothing can be reused. Exclude every path.

Give each path and layer a `reuse` or `exclude` action and a specific reason. A discard returns a
`resolved` receipt. For other decisions check the verified transfer alongside the `pending_transfer`
decision receipt. Retry a lost response with the identical request ID and payload, even after release.
Resume normal dispatch in the same execution. The engine checks the contract and candidate hashes
again before seeding the fresh attempt. Review evidence accompanies the attempt in its validation brief.

**Error codes:** `recovery_conflict` (another decision already won), `recovery_stale` (snapshot, revision or
ownership moved on, or the engine restarted without metadata), `recovery_scope_mismatch` (a selected path is
outside the task's contract or the report belongs to another feature/execution), `recovery_review_required`
(the report was not fully read, or a decision is still pending). Nothing is merged, released or erased on error.

### Verified transfer

Any decision except `discard` builds a **fresh private candidate** under the recovery root
(`candidate-<digest16>`) holding exactly the reused versions, never the source. Before any write the engine
re-reads the current task contract and refuses unsafe, glob, credential-like or case-aliased paths, several
versions of one path, symlinks, renames, deletes, mode changes, an incomplete snapshot, and a base that is no
longer an ancestor of the feature tip or whose selected paths changed since. It then re-reads the candidate,
checks file set and hashes, writes `transfer.json` and only then releases the hold. On failure the hold stays,
the cause is recorded, temporary candidates are removed and `decision.json`/`review.json` are deleted so review
restarts. The transfer is not acceptance: the candidate still goes through the ordinary fidelity, import, lint,
test, review and merge gates when it is seeded into a new attempt.

### Cleanup, restart and metrics

- `coder_cleanup` returns `recovery_pending` before any removal for unresolved owned work or unknown state. No timeout is ever consulted. `coder_end_execution` refuses to close while this execution
  still has held work or unknown state.
- After a restart `coder_begin_execution` re-adopts a hold only if its owner is this exact execution, its task
  is inactive and the recorded worktree matches. Foreign, unknown or still-active holds stay on disk and keep
  blocking removal; reconcile them by hand.
- After an eligible removal the private source snapshot bytes of released holds are purged and a minimal
  `audit.json` remains. Verified `candidate-*` directories are kept.
- Metrics are derived from unique decision receipts, grouped by cause, decision, backend and model, with
  selected, excluded and failed-transfer path counts; `pending` and `unknown` holds are reported separately.

### Zero-commit walk-through

1. A seat leaves an untracked, in-scope test and a forbidden edit; no commit exists. The attempt is rejected and
   held (`recovery_state="captured"`); the branch looks empty, but the snapshot has both files.
2. `coder_plan` surfaces it as pending recovery; replacement is blocked (`recovery_review_required`).
3. Read every page with `coder_recovery_report` until `report_ref` is set.
4. Call `coder_resolve_recovery` with `decision: "salvage"`, the test as `reuse` and the forbidden edit as
   `exclude`. A first attempt that selects the forbidden file is refused (`recovery_scope_mismatch`), leaves
   the source byte-identical and restarts review.
5. Check the transfer: `transfer.json` is `verified`, its file set equals the selected paths and no forbidden
   bytes are present. Only then may `coder_cleanup` remove the original branch.

### Contract defects versus model faults

An `invalid_task_contract` or an infrastructure failure is not a model fault: do not call
`coder_record_feedback` or `coder_suspend_model` for it. Only a verified implementation defect (confirmed by
review or a failing check against the delivered code) counts toward model feedback — the metrics expose this as
`feedback_eligible`, which counts only `implementation_defect` causes.

## Branches & worktrees

Each attempt gets its own branch and sub-worktree:
`<feature_branch>--<TASK-NNN>-a<attempt>` under
`<WORKTREE_BASE_PATH>/<feature_branch>--pool/<TASK-NNN>-a<attempt>/`.
Orphan branches (left by an earlier crash, or a `fidelity_violation` that
was never adopted) are **listed** by every `coder_plan` call and **never
auto-merged**. A branch with a held recovery snapshot is never removable by
`coder_cleanup`; review it with `coder_recovery_report` and decide with
`coder_resolve_recovery`. Only a branch with no hold may be adopted with
`coder_merge` or dropped with `coder_cleanup`.

## Complexity Routing (FEAT-561)

Task complexity is classified deterministically before dispatch using five signal families.
The classification drives model eligibility in both directions (FEAT-987): **complex** and **unknown** tasks run
only on *strong seats* — seats whose exact `(backend, model)` is listed under `complexity.strong_models` — and
**standard** tasks run only on the remaining *plain seats*. A strong seat never receives a standard task, so an
expensive thinking model is not spent on a lint fix or a test run.

### Strong seats are exclusive (FEAT-987)

A seat whose `(backend, model)` is listed in `complexity.strong_models` is a *strong seat* and serves only
`complex` and `unknown` tasks. Every other seat is a *plain seat* and serves only `standard` tasks. This is
enforced at three points:

- **Planning**: `plan()` computes `eligible_seats()` for each classification. For `standard`, it returns only
  plain seats; for `complex` and `unknown`, it returns only strong seats. If a `standard` task has no plain seat
  available, the block code is `standard_seat_unavailable` (the existing `complex_model_unavailable` code is used
  for `complex` and `unknown`).
- **Dispatch admission**: `_run_attempt()` and `prepare_native()` refuse a `standard` task on a strong seat with
  `CoderFailure("standard_seat_unavailable")` before allocating a worktree or creating a native agent.
- **Retry labels**: `_eligible_retry_labels()` returns the labels of plain seats for a `standard` task when
  `strong_models` is non-empty, and `None` (unrestricted) when it is empty.

A strong seat never receives a standard task during planning or the first attempt. After one plain-seat failure,
the next attempt runs on a strong seat (see **One-failure escalation** below).

If `strong_models` is empty, every seat is available to `standard` tasks and the rule has no effect. If the
roster contains only strong seats (no plain seats), `ExecutionPool._roster_warnings()` appends the advisory:

> **Roster has only strong seats; every standard task will block at admission.**

This warning is advisory only; the block code is still `standard_seat_unavailable` when a `standard` task
encounters a strong-only roster.

### Scoring system

Five signal families, each rated 0–2 points (inclusive at thresholds):

| Signal | 0 points | 1 point | 2 points | Notes |
|---|---|---|---|---|
| Max existing cyclomatic complexity (C901) | 0–10 | 11–20 | ≥21 | Ruff C901 over the functions declared in `contract_symbols`; whole MODIFY file when none is declared |
| Distinct impacted symbols, depth ≤2 | 0–9 | 10–29 | ≥30 | Static graph estimate; excludes inferred edges; only symbols declared in files the task modifies are queried |
| Weighted file scope: CREATE + 2×MODIFY | 0–3 | 4–7 | ≥8 | Module (parent directory) count normalized |
| Distinct parent directories | 0–1 | 2 | ≥3 | CREATE or MODIFY actions |
| Task acceptance criteria | 0–4 | 5–7 | ≥8 | Checkbox items only; nested/fenced excluded |

**Hard triggers for complex classification** (any of):
- Total points ≥5
- Maximum existing cyclomatic complexity ≥21
- Blast radius (impacted symbols) ≥30

**What the blast signal measures (FEAT-1040).** Only symbols declared in files the task modifies are queried. Declared
symbols with none edited give `not_applicable`. The details record `referenced_symbols` and
`undeclared_modify_paths`. `downstream_tasks` is still collected, but the default policy (`v2`) does not score it.

**What the cyclomatic signal measures.** For each Python `MODIFY` file, only the functions the
task's Complexity Contract declares in `contract_symbols` are counted: a declared class covers its
methods and a declared function covers its nested functions. A file with no declared function —
or one that cannot be read or parsed — is measured as a whole, as before. The evidence details
record `cyclomatic_values` (the values counted), `cyclomatic_file_max` (the whole-file maximum)
and `cyclomatic_scope` (`symbols` or `file` per path), so a routing decision can be audited.

**Classification outcomes**:
- **Complex**: meets any hard trigger OR all measurements are known and total ≥5
- **Standard**: all applicable measurements known, no hard trigger met, total <5
- **Unknown**: any required measurement missing/unavailable (e.g., Ruff error, wiki query failure)

Unknown tasks also require strong-model candidates until evidence is available.

### Routing rules

- **Standard tasks** use normal roster rotation (round-robin by label) but only on plain seats.
- **Complex/unknown tasks** route only to explicitly configured strong seats:
  - `gpt-5.6-sol` (MCP seat backed by codex)
  - `kimi-k3` (MCP seat backed by nova)
  - `agy` (MCP seat backed by google_coding)
  - `opus` (native seat)
- If the configured seat is unavailable or already occupied in a chunk, the task blocks
  with error code `complex_model_unavailable` (not a dependency block); other ready
  tasks continue independently.
- Retries and fallbacks preserve the strong-model restriction: a failed strong coder
  cannot be retried through a weak seat.
- Exclusive tasks and ordering are preserved; one seat per chunk, never fill a gap
  with an ineligible coder.

### One-failure escalation (FEAT-1040)

A `standard` task always starts on a plain seat. After one plain seat fails, the next attempt runs on a strong seat.

| Plain-seat result | Next step |
|---|---|
| dispatch error, timeout, empty delivery | strong seat |
| red validation | same-seat repair once (unchanged), then strong seat if still red |
| `fidelity_violation` | strong seat (today it ends the task) |
| `merge_conflict`, or any other consolidation result | unchanged: it belongs to the orchestrator |

Admission keeps refusing a `standard` task on a strong seat unless the ladder marks the attempt as escalated, so planning
cannot use this path. The attempt records `escalated_from` (the failed plain seat), the engine logs a warning, and
`sdd-worker` prints `⚠️ ESCALATED <task>: <plain seat> failed (<reason>) → <strong seat>` and lists all escalations with
their count in its final summary. With no strong MCP seat left, the task ends with its original failure, as today.

### Model identity mapping

`complexity` is `SddCoderToolkit`'s own top-level kwarg (a sibling of `roster`,
forwarded to `RosterConfig.complexity` / `ComplexityPolicy` — the toolkit has
no separate `policy` kwarg). Field names follow
`ComplexityPolicy.strong_models: Tuple[StrongModelIdentity, ...]`
(`canonical_model`, `backend`, `model` — there is no `seat_label`); the actual
seat a candidate dispatches through is decided by matching `(backend, model)`
against the `roster` list, not by naming a seat directly:

```yaml
complexity:
  strong_models:
    - {canonical_model: gpt-5.6-sol, backend: codex, model: gpt-5.6-sol}
    - {canonical_model: kimi-k3, backend: nova, model: us.moonshotai.kimi-k3}
    - {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}
    - {canonical_model: opus-4, backend: native, model: opus}
```

An earlier, orphaned `policy: {strong_model_candidates: [{..., seat_label}]}` draft
of this same config was committed directly to `dev` (84fa5d78a, no spec/task) before
this feature landed; `SddCoderToolkit.__init__` never had a `policy` kwarg, so that
shape was inert. Superseded by the `complexity:` block above.

**Operator responsibility**: An operator may maintain a local identity mapping that
connects the canonical candidate (e.g., `opus-4`) to the exact provider model ID
deployed in their environment. Example mapping (operator-maintained, not in spec):

```
canonical: opus-4       → deployed: opus
canonical: gpt-5.6-sol  → deployed: gpt-5.6-sol
```

**Important**: A seat matches only by the exact `(backend, model)` pair listed.
The candidate names are fixed by policy; aliases are not validated as equivalents.
If an operator's environment does not have an exact match for a canonical candidate,
that candidate is unavailable and tasks remain blocked (no silent degradation).

### Evidence and artifacts

Before each dispatch, `coder_plan` collects pre-dispatch measurements and produces
a `ComplexityAssessment` containing:

- Classification (complex/standard/unknown)
- Total and per-component points
- Reason codes (hard trigger matched, e.g., `max_cc_≥21`)
- All raw metric values (C901 max, symbol count, file scope, etc.)
- Assessment ID (SHA-256 of canonical JSON)

Assessments are persisted to
`artifacts/sdd-coder/complexity/<feature-id>/<task-id>/<assessment-id>.json`
before dispatch; an audit write failure blocks that task. Displayed to `sdd-worker`
in the plan output, and referenced in attempt telemetry.

**Freshness**: Measurements are recomputed at planning time. Before dispatch,
task/index/policy/target file hashes and repository HEAD are revalidated. If any
change is detected, planning returns `error.code: complexity_plan_stale` instead of
proceeding with stale assignments — the orchestrator must request an explicit new plan.
This prevents silent assignment changes mid-feature.

### Collector behavior and limits

Evidence collection is asynchronous and bounded:

- **Ruff C901**: Runs in isolation with C901-only rules, ignores repo config, no caching.
  Exit code 2, malformed JSON, or syntax errors make that measurement unknown.
- **Wiki blast radius**: Depth-limited to 2 hops via `wikitoolkit symbols blast … --depth 2`.
  Missing graph revision tokens mean results are snapshots, not atomic. Failed queries or
  truncation are unknown, with the observed count retained as a lower bound.
- **Timeouts & failures**: Collection for a single task has a total budget; if exceeded,
  that measurement becomes unknown. The task is still planned, classified as unknown,
  and routed via strong-model candidates.

Never turn an unavailable tool (e.g., wiki down, Ruff missing) into a fabricated zero.
Unknown measurements preserve evidence state and block is reported clearly.

### Example output from `coder_plan`

```
Complexity routing:
  TASK-001: complex (assessment_id=abc123, max_cc=25, blast=35, score=6) → [gpt-5.6-sol]
  TASK-002: standard (assessment_id=def456, max_cc=8, blast=5, scope=2, score=2) → [qwen, gemini, ergo]
  TASK-003: unknown (assessment_id=ghi789, max_cc=unknown, blast=unknown) → [gpt-5.6-sol, kimi-k3]
  
  Blocked (complex_model_unavailable):
    TASK-004: strong-model candidate gpt-5.6-sol unavailable (offline)
    TASK-005: strong-model candidate kimi-k3 unavailable (already in chunk with TASK-006)
```

The worker displays this evidence and does NOT bypass a `complex_model_unavailable` block
through fallback or self-implementation. Complex/unknown tasks without an available seat
are reported and the feature waits for model availability.

## Conventions & lint backstop (FEAT-553)

Every MCP seat receives the repo's coder rules (`.agent/rules/codebase-conventions.md`
— one consolidated file covering Python, Cython, Rust and the Svelte admin UI — via
`parrot.flows.conventions.load_project_conventions`) inline in its prompt, right after
the `sdd-coder` body. The native seat reads the same file from `.claude/rules/`. Prompts are advisory; the guarantee is ruff rule `TID251`
(`ruff.toml`, `[lint.flake8-tidy-imports.banned-api]`): `requests`, `httpx`, `starlette`,
`fastapi`, `uvicorn` and every `langchain*`/`langgraph`/`langsmith` import fail
`ruff check`, and the engine runs the same check after every attempt (attempt error →
retry on another seat) and again at the merge boundary (`fidelity_violation`, also for
native tasks and re-merges).

When `.agent/rules/codebase-conventions.md` is missing, agents receive a neutral block
pointing to `sdd/CONVENTIONS.md` and the repository's own `CLAUDE.md`/`AGENTS.md`, never
ai-parrot's rules; a WARNING is logged. `parrot sdd install` prints a `note: project
conventions` and `parrot self doctor --sdd` shows the informational `sdd: project
conventions` check, including for an unfilled `sdd/CONVENTIONS.md`.

## Telemetry

Every attempt also records `cost_usd` (`total_cost_usd` in the journal), `cost_source` and `cost_coverage`, and
the per-seat summary aggregates them; an unknown cost stays empty, never zero, and a `partial` total is not the billed
total. See [Antigravity coder seats](antigravity-coder-seats.md) for the vocabulary, the aggregation rules and the
`google_antigravity` (`GEMINI_API_KEY` or `GOOGLE_API_KEY`) and `google_coding` (official `agy` login) credentials.

> **A coding attempt's cumulative token budget is measured in MILLIONS.** A
> 60-turn attempt whose history grows to ~148k tokens consumes ~4.7M cumulative
> tokens (~5.1M if every turn saturates `max_tokens`), because the full history
> is re-sent every turn and the MCP roster path runs at `max_turns=60`
> (`agent_builder.py:134`), not the profile default of 24. `token_budget` is
> NOT a context-window setting: 200,000 would kill every attempt around turn 11.
> Measurements: `artifacts/logs/sdd-coder-count-input-overhead-20260912.md`.

To collect and analyze token usage:

1. Enable telemetry by setting these environment variables:
   - `DEV_LOOP_CODER_TELEMETRY=true` (master switch for the usage-row sink, default False; the durable evidence store is bound regardless)
   - `DEV_LOOP_CODER_LEDGER=true` (bind the observational ledger, default True)
   - `SDD_CODER_TELEMETRY_DIR=/absolute/path` (durable dir, "" = derive from main checkout)

2. Run features normally with `parrot sdd-worker <feature>` — every attempt
   writes exactly one `attempt` row when it returns (success or failure),
   plus one or more `outcome` rows from `_run_task`/`merge()` (a
   `merge_conflict` followed by a repaired `merge()` legitimately produces
   two `outcome` rows for the same attempt; the highest `event_seq` wins).

3. Analyze with `python scripts/analyze_sdd_coder_usage.py --root <telemetry_dir>`
   to get consumption percentiles and budget recommendations.

Dataset schema (`<FEAT-ID>.jsonl`, one file per feature, joined on `attempt_uid`):
| Row kind | Key fields | Description |
|---|---|---|
| `attempt` | `seat_label`, `backend`, `duration_s`, `turns`, `terminal`, `turn_series`, `provider_input_tokens`, `provider_output_tokens`, `ledger_input_tokens`, `ledger_output_tokens`, `ledger_settled_estimate_input_tokens`, `calibration_eligible` | Terminal per-attempt telemetry — provider usage AND the ledger's estimated admission side by side, plus the full `turn_series` |
| `outcome` | `event_seq`, `outcome`, `conflict_file_count`, `unexpected_file_count` | One event per attempt outcome (`merged`, `failed`, `merge_conflict`, ...); the highest `event_seq` per `attempt_uid` is effective |

Note: The `gemini` seat records provider totals only, with no `ledger_*` fields,
because `GeminiOpenAICompatClient` defines no budget adapter, so that seat serves
as the unbudgeted comparison baseline.

## Troubleshooting

- **`roster_empty`** — every configured seat failed its probe; check the
  reasons `coder_plan` printed (missing key, missing CLI). `sdd-worker`
  falls back to the sequential loop.
- **HTTP 400 "Function call is missing a thought_signature"** — a
  regression in `GoogleCompatCodeDispatcher._tool_call_to_openai_dict`'s
  `extra_content` carry-over. Guarded by the opt-in live test:
  `pytest -m live packages/ai-parrot/tests/flows/dev_loop/test_google_compat_live.py`
  (needs `GEMINI_API_KEY`/`GOOGLE_API_KEY`).
- **`seat_busy`** (from `coder_prepare_native`) — the native model is still
  reserved by the task in `held_by_task_id`; a native reservation is released
  only by that task's `coder_merge`. Merge it first, then prepare the next task.
  The engine reports this immediately instead of waiting (a wait here parked
  the whole server on 2026-09-24: the releasing `coder_merge` could never be
  read while the stdio loop was serving requests one at a time — the loop now
  dispatches each request as its own task).
- **`task_already_running`** — a job already owns that task id; check
  `coder_status(job_id)` rather than re-dispatching. If the server
  restarted mid-job, the branch/worktree persists and surfaces as an orphan
  on the next `coder_plan`.
- **uncommitted coder deliveries** — a sandboxed seat has `.git` read-only by
  design and cannot commit; the engine extracts the task's **declared** files
  itself and commits them on the attempt branch (`_commit_declared_changes`,
  FEAT-587 / `ed267c217`). There is no `dirty_task_worktree` rejection. A file
  the coder produced but the task does not declare is never merged and never
  dropped: it surfaces as `fidelity_violation` with `unexpected_files` and the
  `undeclared_files_left_uncommitted` diagnostic.
- **Redis warnings** — dispatch telemetry to Redis is best-effort; a single
  startup warning when `REDIS_URL` is unreachable is expected and harmless.
  Set `REDIS_URL` to enable live event streams.
- **`LLM code dispatch exceeded max_turns=…`** — the in-process seats' library default is 40 turns
  (`LLMCodeDispatchProfile.max_turns`, FEAT-553); the roster path sets 60 via `build_dispatcher`
  (`DEV_LOOP_LLM_MAX_TURNS`), raised per task by the engine from the declared file count (`DEV_LOOP_LLM_TURNS_PER_FILE`, default 6: `min(100, max(base, 30 + 6 × files))`). The effective value is in the `dispatch.completed` payload.

## Execution lifecycle and suspension policy

Each `sdd-worker` invocation owns one execution pool identified by a UUID. The
worker generates this ID at startup and propagates it to every MCP call and
native Agent prompt. The pool spans all chunks, retries, native agents, reviews
and cleanup for that execution.

**Begin execution:** Call `coder_begin_execution(feature, worktree, execution_id)`
before any plan or probe. This reads durable suspension history and applies
recent exclusions before probing eligible models. The configured roster remains
immutable; exclusions and reasons are exposed separately.

**Suspension triggers:**
- Dispatch timeout (including wrapped `TimeoutError`)
- Dispatch exception/nonzero CLI exit/provider unavailable
- Invalid `DevelopmentOutput` or exhausted unsuccessful delivery
- Dirty delivery or file-fidelity violation attributable to coder
- Worker confirms a critical code-review defect

**Suspension semantics:**
- First qualifying failure removes the model from that execution's pool.
- Suspension is durably recorded with validated attribution, reason, timestamp
  and fixed expiry (default 1800 seconds from failure observation).
- A new execution excludes all unexpired matching records before any probe.
- Cooldown expiry only affects new executions; duplicate begin/record/replay
  does not refresh expiry or clear local bans.
- Active pools remain independent; another execution's cleanup cannot mutate them.
- No native or MCP child is cancelled merely because its model was suspended;
  reservations settle explicitly.

**End execution:** Call `coder_end_execution(execution_id)` only after admitted
work settles and persistence succeeds. Keep `recovery_required` blocked until
completion/termination evidence is available.

**Configuration:**
```yaml
kwargs:
  suspension:
    cooldown_seconds: 1800
    history_max_tokens: 1200
```

**Migration:** Existing worktrees without execution IDs continue to work via
the sequential fallback loop. New executions require explicit begin/use/end
and visible exclusions. Coordinate MCP/worker upgrade by restarting the local
server after updating the package.

**Operator inspection:** no dedicated CLI subcommand exists for this feature.
Durable suspension records are `insight.recorded` events (category
`coder_suspension`) in the same shared-repository ledger
`coder_feedback`/`coder_review` already use (`<shared_root>/.parrot/ledger/events.jsonl`,
resolved via `parrot.knowledge.wiki.ledger.service.LedgerService.from_root`) —
read it with `parrot.knowledge.wiki.ledger.coder_suspensions.CoderSuspensionStore`
(`recent()`/`for_execution()`) the same way the engine itself does. Execution
snapshots are NOT in the ledger: they are per-worktree JSON files at
`<worktree>/.sdd-coder/executions/<uuid>.json` (git-ignored, written by the
engine's `_write_execution_snapshot`/`_read_execution_snapshot`); inspect one
directly or via `coder_status`. In tests, force expiry by advancing the
injected fake clock past `expires_at`; never shorten a real suspension by
rewriting a durable timestamp.

**Troubleshooting:**
- `execution_scope_mismatch`: ensure feature/worktree match the original begin call.
- `persistence_degraded`: check ledger permissions; retry idempotently at next status/end.
- `recovery_required`: establish completion/termination before cleanup/end; never assume
  a lost native child exited.
- `suspension_history_unavailable`: fall back to sequential worker loop; do not probe
  under an invented empty history.

## Scoped test selection (FEAT-563)

Cost is proportional to blast radius: a leaf change pays the mirror of directories; a core change
pays the suites of every distribution importing it — once. Full suite and e2e run only in CI.

| Tier | Where | Selection |
|---|---|---|
| `task` | every sdd-coder attempt (guard) | task `## Validation Commands` ∪ mirror; never escalates |
| `merge` | sdd-worker after each merge | mirror ∪ import-impact ∪ core escalation (ledger-deduped) |
| `feature` | qa-runner, QANode, `/sdd-done` | mirror ∪ all Validation Commands ∪ core escalation |

### CLI

```bash
python -m scripts.sdd.select_tests --tier {task,merge,feature} [--base origin/dev] \
    [--task-file sdd/tasks/active/TASK-NNN-x.md] [--worktree <path>] [--run] [--json]
```

Exit codes: `0` — every invocation passed (or, without `--run`, the plan printed cleanly);
`1` — an invocation failed; `2` — usage error, or an empty plan on the `task` tier (a task with
no `## Validation Commands` and no mirrored test directory has nothing to run). `--run` also
records green core escalations in the per-worktree escalation ledger so later tiers skip paying
for the same content twice. `--json` prints the `ScopePlanModel` (tiers, invocations, targets with
their `declared`/`mirror`/`core`/`escalated` reason, `core_hits`, `skipped_escalations`) without
running anything.

### Guard (task tier only)

The kernel is inert everywhere except inside an sdd-coder attempt: `coder_prepare_native`/the
engine's `_run_attempt` write an `AttemptContext` (tier, task id/file, base ref) to
`parrot-test-scope.json` in the **per-worktree** git admin dir (`git rev-parse
--absolute-git-dir` — not the shared common dir, so concurrent attempts never collide). Its mere
presence is what activates `guard_argv`/`guard_bash` (`test_scope/guard.py`) for that attempt;
outside an attempt (no context file) every guard call is a no-op. When the attempt issues a
pytest invocation broader than its task plan (no path, `tests/`, `packages/<dist>/tests`, or
similar), the guard replaces it with the task-tier **verdict** command (action `verdict`:
`python scripts/sdd/select_tests.py --tier task --run --verdict --worktree <worktree>`), which the MCP seats
(`dispatchers/llm.py`'s `_tool_run_command`) and the native Claude hook in `worktree_environment.py` run in its
place; when the plan is empty it **blocks** the command outright (action `block`). A codex seat cannot have its
command rewritten transparently, so `parrot_tools.tool_optimizations.hooks.py` (wired through `.codex/hooks.json` +
`scripts/sdd/codex_hook.sh`) **denies** both: a `verdict` denial quotes the verdict command the seat should run
instead, a `block` denial carries the block message (FEAT-1030).

`guard_bash` decides on one runner command, bare or wrapped the way native coders write it. It peels, in this order:

- a leading `cd <worktree root> &&`;
- `source <path>/bin/activate &&`, which the rewritten command keeps;
- a trailing `2>&1` and a final `| tail …` or `| head …`, which the rewritten command drops.

Anything else that is compound is allowed untouched and left to the engine gate: a second command, `;`, `||`, another
pipe, a redirection to a file, or a `cd` to any other directory (FEAT-1029).

### Core detection and escalation

A changed source module is *core* when its **direct** source fan-in — the number of source
modules that import it, found by one AST pass over the worktree
(`test_scope/impact.py`'s `ImportIndex`/`source_fanin`) — is `≥ DEFAULT_CORE_FANIN_THRESHOLD`
(30), or its path is listed in `CORE_PATHS` (the override for AST-under-counted dynamic
imports/registries/the `parrot.tools.<x>` ↔ `parrot_tools.<x>` meta_path redirect — regenerated
by `scripts/sdd/regen_core_paths.py`, which `--check` re-verifies against the committed tuple).

Direct, not transitive, since FEAT-620. A transitive walk inherits the upstream closure of any
hub the module happens to be imported by, which saturates the metric: measured on `dev` at
`76a7d7b22`, the self-contained leaf `outputs/a2ui/linked/dsl.py` scored **1041** against
`clients/base.py`'s **1024** — the leaf ranked *higher* than genuine core, and every `ai-parrot`
module landed in the same ~1024–1041 band, so no threshold could separate them. Direct importers
do: 2 for that leaf against 35, 31 and 151 for `clients/base.py`, `bots/abstract.py` and
`tools/abstract.py`.

A core hit escalates the **package suite** of every distribution that (transitively) imports
the changed module — never the whole repo — and only on the `merge` and `feature` tiers; the
`task` tier never escalates, so a single sdd-coder attempt stays fast regardless of what it
touches.

> **Cost callout (code review, 2026-09-17) — resolved by FEAT-620, 2026-10-01.** As written,
> `CORE_PATHS` had 724 measured entries, and the two files the spec uses as worked examples —
> `clients/base.py` and `bots/abstract.py` — both escalated to ~25 of the repo's ~26
> distributions (near-total-repo). The finding was right, and the cause turned out to be the
> metric rather than the tuning: `source_fanin` was transitive and saturated, so `CORE_PATHS`
> (derived from it) inherited the same flaw. FEAT-620 took the second of the three options this
> callout listed — re-running the measurement with a narrower curation pass — after making the
> metric direct: the list is now **29 entries**, every one carrying its measured direct-importer
> count, and `DEFAULT_CORE_FANIN_THRESHOLD` is 30. `XDIST_SAFE_DISTRIBUTIONS` still ships empty
> (S3), so a genuine core hit is still a large serial run the escalation ledger pays once per
> core-file content (see below) — that part of the callout stands. Regenerate with
> `python -m scripts.sdd.regen_core_paths --threshold 30`; do not hand-edit the tuple.

### Escalation ledger

Because a core escalation can be expensive, it is paid **once per content**: `record_
green_escalation`/`pending_escalations` (`test_scope/context.py`) key each distribution's
escalation by the git **blob hash** of the core file that triggered it, in
`parrot-test-scope-escalations.json` (per-worktree git admin dir, alongside the attempt context).
A green run for a given blob hash is skipped on later tiers; a changed blob hash (new content) or
a red run re-arms the escalation. A missing or malformed ledger is treated as **empty** — the
kernel always fails open to "run the escalation again", never silently skips one because its
bookkeeping was unreadable.

### Agent flags and marker expression

Every kernel-built pytest invocation applies `AGENT_FLAGS` (`-q --tb=short -p no:cacheprovider -o
log_cli=false`) and the marker expression `AGENT_MARKER_EXPRESSION = "not e2e and not real_llm and
not integration"` (`-m`), so agent-run tiers never pull in the suites CI alone owns.

### xdist allowlist

`XDIST_SAFE_DISTRIBUTIONS` (`test_scope/policy.py`) is the set of distributions proven safe under
`-n auto` (same per-test outcome as serial, twice). It is currently **empty**: the FEAT-563 S3
spike (`artifacts/logs/feat-563-s3-xdist.md`) could not complete a full serial-vs-xdist comparison
for any distribution within its time budget (`ai-parrot` alone extrapolates to ~2.3h for one
serial pass), and spec R7 ("either proven or excluded") makes the fail-safe default exclude every
distribution until new evidence lands. Add an entry only with a fresh comparison log.

### Codex operator config inheritance (R3b)

Codex **development** dispatches (`CodexCodeDispatchProfile`) no longer pass
`--ignore-user-config`, so the operator's `~/.codex/config.toml` — including its
`hooks.json`-driven `PreToolUse` hook — applies, which is what lets the codex-seat scope guard
above fire at all. Codex **review** profiles (`CodexCodeReviewProfile`,
`CodexAdversarialReviewProfile`) still pass `--ignore-user-config` and stay pinned: a review's
model/sandbox/approval must never vary with the operator's local config.

## Diff-scoped lint (FEAT-1025)

Automated fixes and formatting are confined to the delivery's original diff.
A touched path does not authorize rewriting its untouched lines: permission to
fix a diagnostic is decided by every edit in its fix, not by the diagnostic's
first line, and a fix with one out-of-scope edit is rejected atomically.
Diagnostics still read the whole file, so a finding on an untouched line is
reported as residual debt — never an instruction to clean it up. Read-only
whole-file diagnostics and permission to edit stay distinct.

### Public API

- [run_lint_pass](ref:parrot.flows.dev_loop.sdd_coder.lint) — the one writer:
  engine merge boundary and shared CLI both delegate to it.
- [Lint command](ref:parrot.sdd.scripts.lint_scope) — `parrot sdd lint
  check|apply`, the packaged CLI every non-engine surface invokes.
- [run_bounded explicit stdin](ref:parrot.flows.dev_loop.procs) — bounded
  subprocess runner whose `input_text` feeds formatter stdin.

### Configuration and migration

- **Ruff configuration is required for writes.** For each selected file the
  pass searches from its parent up to the checkout root: `.ruff.toml`, then
  `ruff.toml`, then a `pyproject.toml` with a `[tool.ruff]` table (a pyproject
  without that table does not stop the search). Every Ruff child is pinned
  with `--config`, so user-home and above-checkout configuration can never
  activate a write policy. Local `extend` chains are honoured; malformed,
  cyclic, outside-checkout or symlink-escaping extensions are rejected with
  `invalid_config` — never a fallback to default fixes.
- **Nested configs run from their own directory.** With `--config`, Ruff
  resolves path-based settings (`per-file-ignores`, `exclude`, `src`) against
  the process working directory, so files are grouped by resolved
  configuration and every child runs with its cwd set to that configuration's
  directory; report paths are mapped back to checkout-relative.
- **No Ruff configuration**: Ruff autofix and configured-style diagnostics are
  skipped (`ruff_not_configured`); the explicit correctness selection
  (`error_select`, default E9/F63/F7/F82) still runs read-only under
  `--isolated`. Configured Black is independent and may still format in scope.
- **Roster policy, one source.** The CLI builds its `LintConfig` from the same
  roster the engine reads (`kwargs.lint` next to `kwargs.roster` in
  `.parrot/mcp-toolkits.yaml`), loaded through the engine's roster-loading
  path. `autofix`, `autofix_unfixable`, `formatter` and `error_select` come
  from the roster; no roster means `LintConfig()` defaults; an unloadable
  roster is `invalid_config` and zero writes. `format_scope: file` is
  engine-only: the CLI always runs `changed-lines` and notes a roster `file`
  value once as `.: out_of_scope format_scope=file is engine-only`.
- **Protected F401.** `autofix_unfixable` (default `F401`) is passed as
  `--unfixable` and added to the repository's own unfixable rules: those
  findings are reported, never fixed — Ruff's safe F401 fix deletes
  intentional re-exports.
- **Migration.** The historical no-base whole-file fallback is gone:
  `diff_base=None` in default mode skips writes (`scope_unavailable`), and
  there is no fallback to `HEAD~1`, another branch or whole-file mode.
  Explicit `format_scope="file"` remains as an engine-only opt-in for already
  configured repositories; it does not bypass configuration, dirty-tree, path
  or safe-fix checks. The CLI has no flag that widens scope.

### Usage examples

```bash
# Standalone worker, per task: commit the task first, then lint the task diff.
git rev-parse HEAD   # <task-base-sha>, noted before implementation
# ... implement, git add <task files>, git commit ...
parrot sdd lint apply --worktree <wt> --base <task-base-sha> \
    --path src/pkg/a.py --path src/pkg/b.py

# Hook / closeout, cumulative feature diff: base is the flow's own base_branch
# from its index, never HEAD~1 or a repo-wide default. No --path: changed
# Python files are derived from the resolved merge base.
parrot sdd lint apply --worktree <wt> --base origin/<base_branch> --deadline-s 120

# Read-only check (sdd-done --dry-run, hand implementation): no source, index
# or commit writes; --commit-message exists only on apply.
parrot sdd lint check --worktree <wt> --base origin/<base_branch>
```

`--path` is repeatable and literal; an explicit unchanged path grants no write
scope. `apply` commits accepted edits itself (default message `style: apply
diff-scoped SDD lint`) and stages only the paths it wrote. Both verbs emit the
`LintReport` JSON on stdout — read `skipped`, `errors`, `residual` and
`tool_error` on **every** exit code. After any commit the command made,
validate the final HEAD (the worker's step (f) does this).

### Reports and recovery

`LintReport.skipped` entries are `<repo-relative-path>: <reason-code>
<detail>` (`.` for pass-level skips). Reason classes and exit precedence:

| Reason code | Class | Exit when alone |
|---|---|---|
| `ruff_not_configured`, `out_of_scope`, `conflicting_fixes`, `unsupported_file` | policy | 0 |
| `scope_unavailable`, `invalid_config`, `dirty_worktree`, `stale_snapshot`, `tool_unavailable`, `tool_failed`, `interrupted_pass`, `deadline_exceeded` | failure | 2 |

Exit precedence is **1, then 2, then 0**: exit 1 means `errors` (correctness
findings) is non-empty whatever else happened, so a tool failure never hides a
correctness error. Exit 1 does not mean the pass completed — on exit 2, or on
exit 1 with a failure-class reason or a `tool_error`, a caller must not record
the lint pass as performed. An argument error exits 2 without a report.
`tool_unavailable` applies only to a tool the repository configures; an
unconfigured tool is not a skip.

- **Ownership bases.** A standalone task owns its task-base diff; the hook and
  closeout own the cumulative feature diff against `origin/<base_branch>`. The
  engine passes its consolidation diff base; a base that is not an ancestor of
  HEAD (the re-merge case) is reduced to `merge-base(<base>, HEAD)` so sibling
  tasks' hunks are never presented as this task's lines, and an unresolvable
  merge base authorizes no writes (`scope_unavailable`).
- **Clean-state requirements.** An apply pass requires a clean tracked
  worktree and empty index (`dirty_worktree` otherwise) and refuses selected
  untracked paths. HEAD, file and configuration bytes are snapshotted before
  planning and rechecked before any write; a change in between is
  `stale_snapshot` and nothing is overwritten.
- **Interrupted-pass journal.** Before the first write the pass records a
  journal in the worktree's own Git directory (pre-image and candidate blobs
  per path). The next apply recovers it: if HEAD still matches and every
  journaled path holds exactly its pre-image or candidate bytes, the
  pre-images are restored and a fresh pass proceeds; otherwise nothing is
  touched and the report carries `interrupted_pass`. A killed pass never
  leaves a permanently dirty tree that later passes silently skip.
- **Deadline.** `--deadline-s` bounds the whole invocation; each child's
  timeout is the smaller of `LINT_TIMEOUT_S` and the time left, and the write
  phase starts only before the deadline — on expiry nothing is written and the
  report carries `deadline_exceeded`. The hook's 120 s lint deadline plus the
  retained 150 s pylint cap stay under its 300 s timeout.
- **Conservative limits.** Detected renames/copies, non-UTF-8 sources,
  ambiguous edit coordinates and unsafe paths are visible skips
  (`unsupported_file`), never guesses. A genuinely added file authorizes its
  whole content; empty ranges and deletion-only changes authorize no writes.

### Gotchas

- Correctness diagnostics are unchanged: `errors` reports the original
  findings even when their source lines are untouched (a deletion elsewhere
  can cause an undefined-name regression), and they remain merge blockers.
  Scope skips are visible but do not imply a clean lint result.
- Formatter candidates are validated as a unit against the frozen original
  snapshot: one replacement of an untouched line rejects the whole candidate
  (`out_of_scope`), and no partial formatter patch is committed. Range flags
  (`black --line-ranges`, `ruff format --range`) are only an optimization.
- A repeated pass with no remaining eligible edits is a no-op and creates no
  commit; residual findings never justify widening the original delivery
  scope. Unsupported files and missing bases have no fallback.
- Formatter stdin runs through `run_bounded`'s explicit `input_text` pipe;
  without it the child's stdin stays `DEVNULL`, and the timeout/cancellation
  guarantees (process-group kill, rc 124) are unchanged.

## Related

- Spec: `sdd/specs/sdd-worker-subagents.spec.md`
- Spec: `sdd/specs/sdd-coder-utility-seat.spec.md` — FEAT-1048 utility seat: candidate recording and validation-log condensation
- Spec: `sdd/specs/sdd-lint-diff-scope.spec.md` — the diff-scoped lint policy above.
- Brainstorm: `sdd/proposals/sdd-worker-subagents.brainstorm.md`
- The FEAT-323 dev-loop pool (`DevAgentPool`/`TaskScheduler`/
  `SubWorktreeManager`) this kernel composes but does not replace.
- `wiki/tools/mcp-local-toolkits.md` — the local MCP toolkit mechanism this
  server is an instance of.
## Shared environment protection

Task agents may read and execute the main checkout's Python environment, but
must never install, uninstall, recreate, or repair files in it. Use installed
tools directly or `uv run --no-sync`. Dependency declarations may be changed
within task scope with `uv add --no-sync` / `uv remove --no-sync`. For installation,
create a real task-local environment and pass its interpreter explicitly to
`uv pip install --python .task-venv/bin/python ...`, or report the requirement
to the main-checkout operator for controlled installation.

`worktree_environment.py` builds the shared Bubblewrap runner used by all
in-process dispatcher subprocesses, including patch application. Native Claude
`sdd-worker` and `sdd-coder` definitions wrap Bash via `PreToolUse`; programmatic
Claude dispatch also injects these hooks because prompt loading strips YAML
frontmatter. Direct file-tool writes into shared environments, including symlink
aliases, are rejected. Codex workers must retain their host's workspace sandbox
and must not grant writable access to the shared environment.

The runner exposes the host filesystem read-only, with writable mounts for the
checkout and common Git directory and private `/tmp`. Claude Code's scratchpad
root (`/tmp/claude-<uid>`) is bound back over the private `/tmp`, so a seat's
session scratchpad survives from one Bash call to the next instead of vanishing
with each command. Shared environments remain
read-only even when inside a writable checkout. Child scripts inherit these
mounts; package-manager allowlists are only early feedback. Task package source
directories are prepended to `PYTHONPATH` so tests exercise the task checkout.

The native `PreToolUse` hook also applies RTK itself. When both RTK's global hook
and this one rewrite a Bash call, the host keeps only one rewrite and does not
define which. Usually the sandbox wrapper of the *original* command wins, so RTK's
output compaction is lost; sometimes RTK's rewrite wins, and that command runs
outside the sandbox (`issue:6756c929a450`). The hook therefore runs the command
(after the test-scope guard, which must see the raw runner) through `rtk rewrite`
when `rtk` is on `PATH`, and RTK runs inside the sandbox. It trusts only the
printed command: the exit status is RTK's permission verdict (0 allow-listed,
3 ask, 2 denied with no output), and this hook grants no approval. The command
is passed after `--`, so one that starts with `-` is never read as an RTK
option. Any RTK failure keeps the original command. Set `PARROT_SANDBOX_RTK=0` to turn this off.
Keeping RTK's global hook out of sandboxed sessions is still required, because
any other hook that rewrites the command can drop the sandbox wrapper.

RTK's data directory (`$XDG_DATA_HOME/rtk`, default `~/.local/share/rtk`) stays
read-only. It holds `trusted_filters.json`, the trust store for project-local
`.rtk/filters.toml`; a seat that could write it could trust its own filter and
change what RTK shows to the orchestrator and to people outside the sandbox, for
example hiding `FAILED` lines. RTK skips its history and `tee` writes when they
fail, so the only cost is that `rtk gain` does not count sandboxed runs.

Linux hosts require Bubblewrap (`bwrap`) and permission to create its namespaces.
A missing executable or namespace failure stops the command; there is no
unsandboxed fallback. Nested container deployments must permit Bubblewrap or
provide a compatible execution host. Other CLI backends need equivalent host
filesystem protection; prompts alone are not a security boundary. This does not
isolate network services or untrusted tools running in external MCP processes.
