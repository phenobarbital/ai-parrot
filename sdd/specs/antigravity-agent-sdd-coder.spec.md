---
type: feature
base_branch: dev
projects: [ai-parrot, ai-parrot-client-google, dev-loop, sdd-tooling]
tags: [antigravity, sdd-coder, gemini4, dev-loop, live-testing]
docs:
  policy: required
  pages:
    - wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md
    - wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md
  api_modules:
    - parrot.flows.dev_loop.dispatchers.google_antigravity
    - parrot.flows.dev_loop.dispatchers.antigravity_remote
    - parrot.flows.dev_loop.dispatchers.agy_usage
---

# Feature Specification: Antigravity Agent as an sdd-coder Seat & Live E2E Verification

**Feature ID**: FEAT-966
**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: approved
**Target version**: next minor

Source: `sdd/proposals/antigravity-agent-sdd-coder.brainstorm.md` (Recommended Option A).

---

## 1. Motivation & Business Requirements

### Problem Statement

`sdd-coder` (`parrot mcp-local sdd-coder`) orchestrates parallel, task-scoped coding attempts on isolated git
sub-worktrees for `sdd-worker`. It is proven in production with Claude Code (`native`/`claude-code`), Codex
(`codex`), Amazon Bedrock Mantle (`nova`) and Gemini OpenAI-compat (`google-compat`) seats.

Google offers two Antigravity coding-agent surfaces:

1. **Gemini Managed Agent API (`antigravity-preview-09-2026`)** — reachable through
   `GeminiClient.run_managed_agent` and the remote-environment helpers in `ai-parrot-client-google`, but not wired
   into any `dev_loop` dispatcher or into `sdd-coder`.
2. **Local Antigravity CLI (`agy 1.5.24`)** — partially wired as `backend: google_coding`, never validated
   end-to-end as an `sdd-coder` seat, and missing production invariants: `dispatch_kind` is recorded as
   `"in-process"`, no token/cost usage is emitted, `PARROT_SDD_AGY_UNATTENDED=1` is not set, the community snap is
   not refused, the model catalog is stale, and the subagent prompt is the Claude-worded one.

There is no live evidence that either surface can execute a real `sdd-coder` task (write code + tests, pass scoped
`pytest`, emit a valid `DevelopmentOutput`, pass the file-fidelity and banned-import gates, merge cleanly, report
wall-clock and cost) when `sdd-worker` runs on any host (Claude Code, Codex or `agy`).

### Goals

- **G1 — API seat.** A new `google_antigravity` backend runs `antigravity-preview-09-2026` as an `sdd-coder` seat
  through the standard `parrot-sdd-coder` MCP tools, on any `sdd-worker` host.
- **G2 — Hardened CLI seat.** `google_coding` closes its six verified gaps (dispatch attribution, usage/cost
  emission, unattended flag, snap refusal, hook preflight in the attempt checkout, `agy`-native prompt + current
  model catalog).
- **G3 — Coexistence.** Both backends can sit in `kwargs.roster` at the same time as distinct `(backend, model)`
  seats and run in the same parallel wave.
- **G4 — Measurement, never enforcement.** Every attempt row and live report exposes
  `{wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source, cost_coverage}`. Unknown values stay `null`;
  token-price figures are labelled estimates; no run is aborted on cost.
- **G5 — Empirical grounding.** A gated live probe decides the API bridge (local tools vs remote sandbox sync) and
  captures the `agy` stream usage shape before the API dispatcher is finished.
- **G6 — Live proof.** An opt-in pytest suite runs the full `SddCoderToolkit` lifecycle against real seats in a
  `tmp_path` repository, and a script under `scripts/` proves the real MCP stdio boundary.
- **G7 — Safety preserved.** Reviewer ban intact, provider imports lazy (FEAT-523), no unattended `agy` spawn
  without a runnable permission hook in the attempt checkout, remote changes validated against a complete manifest
  before anything is applied locally.

### Non-Goals (explicitly out of scope)

- Deferred: `agy-acp-session-dispatcher` — persistent `agy acp` JSON-RPC bridge; only justified if
  `agy --print --output-format stream-json` proves unstable or cold-start latency becomes a bottleneck.
- Deferred: `antigravity-cost-budget-enforcement` — hard USD/token caps aborting attempts; the operator asked for
  measurement only.
- Deferred: `antigravity-reviewer-seat` — Antigravity in `sdd-codereview` / `sdd-secondopinion`; barred by
  repository policy (`JudgeBackend`, `CLAUDE.md`).
- Deferred: declared file **deletions** through the remote-sync bridge — rejected with an explicit
  unsupported-operation error; build when a task needs a remote seat to delete files.
- Options B (CLI only), C (API only) and D (`agy acp`) were rejected in the brainstorm.
- No refactor of `feature_launcher.py`: its helpers are imported as they are.

---

## Governing Decisions

<!-- decision-audit: input_digest=sha256:74319290507a3bcf4755cdff8f08a4ccf153314d624f3f5488bb370c70b0b667 evaluation_digest=sha256:928a7c025fd8ecdeaed97b8b0463f742e377e350ffd05f3ab50b30d4868e3766 rules_version=1 status=pass -->

## 2. Architectural Design

### Overview

Two Antigravity seats, one shared measurement contract, one probe that settles what cannot be decided on paper.

**Phase 0 — live probe (gate).** `test_antigravity_live.py` probes, under explicit opt-in:
- **C1** — does `antigravity-preview-09-2026` call client-side function tools passed to `run_managed_agent`
  (with `environment=None` and with `environment="remote"`)?
- **C2** — remote sandbox round trip: create environment, upload a stub + test + read-only contract file, run the
  agent, list the complete tree, compare content hashes, download, delete.
- **A** — `agy --print … --output-format stream-json` under `PARROT_SDD_AGY_UNATTENDED=1` with the managed hook
  installed in the temp checkout: stream event shape, usage/cost fields, hook denial of an out-of-checkout command.

The probe writes a verdict file (`sdd/state/FEAT-966/probe-verdict.json`) that later modules read. It is run by the
operator on the host: a sandboxed coder seat has no provider credentials.

**`google_antigravity` seat.** `GoogleAntigravityDispatcher` subclasses `LLMCodeDispatcher` and overrides only
`_dispatch_loop`. It inherits the queue/start/fail event publishing, semaphore, wall-clock cap, cwd containment,
event-registry injection and terminal-telemetry hook. Two bridges:

- `remote_sync` (**always built**, the guaranteed path): baseline manifest → upload → `run_managed_agent(environment_id=…)`
  → complete listing → diff validated **before** any download is selected → declared CREATE/MODIFY results written
  under `cwd` → environment deleted in a shielded `finally`. The engine's existing `_commit_declared_changes`,
  fidelity, lint and task-tier validation then gate the merge exactly as for any other sandboxed seat.
- `local_tools` (**built only if the probe verdict says C1 is supported**): the managed agent calls the same
  cwd-confined tools `LLMCodeDispatcher._run_tool` already implements.

`GeminiClient` already emits `AfterClientCallEvent` through `_lifecycle()` / `_finish_call()`; the dispatcher
injects the run registry into the client and emits **no** second usage event.

**`google_coding` seat.** Before spawning `agy`, the dispatcher refuses the snap build and (for unattended runs)
requires a current, runnable permission hook **in the attempt `cwd`**, reusing `feature_launcher` helpers. The
process environment comes from `agy_environment(…, unattended=True)`. A new `AgyUsageCodec` folds the stream into
one usage observation; the dispatcher emits one `AfterClientCallEvent` and terminal `AttemptTelemetry` on every
exit path. The `sdd-coder` prompt is loaded from the packaged Antigravity asset.

**Measurement.** One durable path: dispatcher terminal `on_attempt_telemetry()` → `AttemptTelemetryCollector.record()`
→ `AttemptRecord.usage` → job journal → `AttemptUsageRow` + `SeatUsageSummary` → MCP and live reports.
`cost_source` and `cost_coverage` travel with every cost. The report boundary maps `duration_s → wall_clock_s`,
provider token counters → `input_tokens`/`output_tokens`, `total_cost_usd → cost_usd`.

**Owner decisions (resolved 2026-12-04, see §8):**
- `google_antigravity` records `dispatch_kind="sdk"`; `google_coding` and `gemini` record `"cli"`.
- Both Antigravity seats are listed in `complexity.strong_models` in the example config:
  `google_antigravity` / `gemini-4-neon` and `google_coding` / `gemini-4-neon-high`.
- Live defaults: `PARROT_LIVE_ANTIGRAVITY_API_MODEL=gemini-4-neon`, `PARROT_LIVE_AGY_MODEL=gemini-4-neon-medium`.
- Roster `effort` applies to `google_antigravity`: it is written to the profile's `thinking_level` and passed to
  `GeminiClient`.
- The live steps (M0 probe, M9 suite) are run by the operator on the host.
- `bridge_mode` defaults to `remote_sync`; the `local_tools` task flips the default when it lands.

### Component Diagram

```
sdd-worker (any host) ──MCP──→ SddCoderToolkit ──→ SddCoderEngine ──→ build_dispatcher(spec)
                                                        │                   ├─→ GoogleAntigravityDispatcher(LLMCodeDispatcher)
                                                        │                   │      ├─ remote_sync: antigravity_remote (manifest/diff) + GeminiClient environments
                                                        │                   │      └─ local_tools: LLMCodeDispatcher._run_tool via request-scoped tools
                                                        │                   └─→ GoogleCodingDispatcher ──→ agy CLI
                                                        │                          ├─ preflight: require_official_agy + _require_agy_hooks(cwd)
                                                        │                          └─ AgyUsageCodec → AfterClientCallEvent
                                                        │
        AttemptTelemetry (cost + source + coverage) ──→ AttemptTelemetryCollector.record()
                                                        └─→ AttemptRecord.usage → AttemptUsageRow / SeatUsageSummary → reports
```

### Integration Points

| Existing Component | Integration Type | Notes |
|---|---|---|
| `LLMCodeDispatcher` | extends | `GoogleAntigravityDispatcher` overrides `_dispatch_loop` only |
| `GeminiClient.run_managed_agent` + environment helpers | uses | lazy import inside the client factory |
| `Gemini4AgentsMixin.list_environment_files` | modifies | new `strict` keyword: raise instead of returning a truncated list |
| `GoogleCodingDispatcher` | modifies | preflight, unattended env, usage event, terminal telemetry, prompt host |
| `feature_launcher` helpers | uses | `require_official_agy`, `agy_is_snap`, `_require_agy_hooks`, `agy_environment` — imported unchanged |
| `load_subagent_definition` | modifies | new `host` keyword selects the packaged Antigravity prompt |
| `AttemptTelemetry`, `SeatUsageSummary`, `AttemptUsageRow` | modifies | nullable cost + provenance + coverage, backward-compatible defaults |
| `AttemptTelemetryCollector.record` | modifies | copies terminal cost fields into `AttemptRecord.usage` on every exit path |
| `SddCoderEngine._usage_attribution_for` | modifies | `dispatch_kind` for `google_coding`/`gemini`/`google_antigravity` |
| `summarize_job_seats` / `_fold_attempt` | modifies | partial/mixed cost aggregation |
| `DevAgentBackend`, `build_dispatcher`, `RosterProbe`, `catalog` | modifies | register `google_antigravity`; snap refusal in the probe |
| `SddCoderEngine._commit_declared_changes` | uses | unchanged: already extracts uncommitted declared files from a sandboxed seat |

### Data Models

```python
# models/telemetry.py
CostSource = Literal["provider", "pricing_table_estimate", "quota/unavailable", "unavailable", "mixed"]
CostCoverage = Literal["model_tokens_only", "total_reported", "partial", "unknown"]

class AttemptTelemetry(BaseModel):
    ...                                           # existing fields unchanged
    total_cost_usd: Optional[float] = Field(None, ge=0)
    cost_source: CostSource = "unavailable"
    cost_coverage: CostCoverage = "unknown"

# AttemptRecord.usage (existing Dict[str, Any]) gains the keys
#   "total_cost_usd", "cost_source", "cost_coverage"     — no new model

# models/google_antigravity.py
class GoogleAntigravityDispatchProfile(LLMCodeDispatchProfile):
    llm: str = "google_antigravity:gemini-4-carbon"
    bridge_mode: Literal["remote_sync", "local_tools"] = "remote_sync"
    thinking_level: Optional[str] = None   # roster effort; validated per model by GeminiClient
    max_remote_files: int = Field(default=2000, ge=1, le=20000)
    max_remote_bytes: int = Field(default=20_000_000, ge=1)
```

### New Public Interfaces

See the Interface Skeletons in §3. Public additions: `GoogleAntigravityDispatcher`,
`GoogleAntigravityDispatchProfile`, `AgyUsageCodec`, the `antigravity_remote` manifest functions,
`measurement_projection()`, backend id `"google_antigravity"`.

---

## 3. Module Breakdown

#### Necessity Ladder

| Module | Rung | Reuses (evidence) | Serves | New code | Est. LOC |
|---|---|---|---|---|---|
| M0: Live capability probe | R7 | `GeminiClient.run_managed_agent` — verified: `gemini4_agents.py:177`; `_require_agy_hooks` — `feature_launcher.py:1125`. Nothing probes Antigravity live: Does NOT Exist `test_antigravity_live.py` (query: `ls packages/ai-parrot/tests/flows/dev_loop \| grep -i antigravity`) | G5, AC-1, AC-2 | test module only | 0 |
| M1: Cost provenance schema | R6 | `AttemptTelemetry` — `models/telemetry.py:43`; `SeatUsageSummary` — `session_state.py:426` | G4, AC-9 | fields at existing models | ~20 |
| M2: Cost transport & attribution | R7 | `AttemptTelemetryCollector.record` — `engine.py:354`; `_fold_attempt` — `summary.py:139`; `build_attempt_row` — `sdd_coder/telemetry.py:163`. Nothing carries provenance: Does NOT Exist `cost_source` / `cost_coverage` (query: `grep -rn "cost_coverage\|cost_source" packages/ai-parrot/src`) | G4, AC-9, AC-10, AC-11 | 1 aggregation function, 1 projection function, field copies | ~90 |
| M3: `AgyUsageCodec` | R7 | pattern `CodexUsageCodec` — `codex_usage.py:14`; `CompletionUsage` — `parrot/models/basic.py`. Does NOT Exist `AgyUsageCodec` (query: `grep -rn "AgyUsageCodec" packages/`) | G2, G4, AC-6 | 1 class | ~70 |
| M4: `google_coding` hardening | R7 | Preflight and environment are reused: `require_official_agy` — `feature_launcher.py:368`; `_require_agy_hooks` — `:1125`; `agy_environment` — `:1069`; usage-event shape — `codex.py:786`. Remaining new code is the emission: Does NOT Exist `set_event_registry_resolver` / `AfterClientCallEvent` in `google_coding.py` (query: `grep -n "AfterClientCallEvent\|set_event_registry_resolver" DL/dispatchers/google_coding.py`) | G2, G7, AC-4..AC-7 | 3 private methods, 1 setter | ~110 |
| M5: Remote manifest & diff | R7 | `hashlib` (stdlib). Does NOT Exist any remote manifest helper (query: `grep -rn "baseline manifest\|RemoteManifest" packages/`) | G7, AC-12 | 3 models, 3 functions | ~170 |
| M6: `google_antigravity` dispatcher (remote_sync) | R7 | `LLMCodeDispatcher.dispatch/_create_client/_emit_attempt_telemetry` — `llm.py:167,1065,744`; environment helpers — `gemini4_agents.py:349-430`; `parse_task_files` — `sdd_coder/fidelity.py:41`. Does NOT Exist `GoogleAntigravityDispatcher` (query: `grep -rn "GoogleAntigravity" packages/`) | G1, G7, AC-3, AC-8, AC-12, AC-18 | 1 profile, 1 dispatcher class | ~245 |
| M7: `local_tools` bridge (conditional) | R7 | Tool bodies are reused: `LLMCodeDispatcher._run_tool` — `llm.py:1525`; `_tool_schemas` — `llm.py:1343`; request-scoped tools — `clients/base.py:1785`. No managed-agent caller exists in `dev_loop`: Does NOT Exist `GoogleAntigravityDispatcher` (query: `grep -rn "run_managed_agent" DL/`) | G1, AC-13 | 1 method + thin tool adapters | ~80 |
| M8: Seat wiring, examples, docs | R6 | `DevAgentBackend` — `models/base.py:429`; `build_dispatcher` — `agent_builder.py:173`; `_KEY_RULES`/`_CLI_RULES` — `roster.py:20,24`; `BackendInfo` — `catalog.py:280`; `EFFORT_FIELD_BY_BACKEND` + `apply_effort_to_profile` — `effort.py:13,118` | G1, G2, G3, AC-3, AC-5, AC-16, AC-18 | entries at existing sites | ~65 |
| M9: Live E2E suite | R7 | `SddCoderToolkit` — `sdd_coder/toolkit.py:81`; live-gate pattern — `tests/flows/dev_loop/test_shell_prefix_live.py:16`. Does NOT Exist `test_antigravity_live.py` (query as M0) | G6, AC-14 | test module only | 0 |
| M10: MCP verification script | R7 | `mcp.client.stdio.stdio_client` — `packages/ai-parrot/pyproject.toml:475`; `measurement_projection` (M2). No script drives the server over stdio: Does NOT Exist a `stdio_client` caller (query: `grep -rln "stdio_client" packages/*/src scripts`) | G6, AC-15 | 1 script | ~250 |

Totals: 11 modules — reuse 0 · stdlib/platform 0 · dependency 0 · single change 2 · new 9 · deferred 4 · est. new LOC ~1100

- This table is binding downstream. A task that needs a public symbol, a file or a dependency that is not here
  goes back to the spec; it is not added during implementation.
- "Est. LOC" is new non-test lines, rough.

#### Delegation-eligible modules

| Module | Eligible? | Decided patterns / exact contracts | Why not (if no) |
|---|---|---|---|
| M0 | no | — | needs live credentials and operator judgement on the verdict |
| M1 | yes | field names, types and defaults fixed in §2 Data Models | — |
| M2 | yes | aggregation rules fixed in §7 "Cost aggregation rules" | — |
| M3 | yes | mirrors `CodexUsageCodec`; tolerant key search; never fabricates zeros | — |
| M4 | yes | preflight order and error mapping fixed in the skeleton | — |
| M5 | yes | validation order and error codes fixed in the skeleton | — |
| M6 | no | — | depends on the probe's C2 evidence (listing scope, hash source) |
| M7 | no | — | built only on a `supported` verdict; tool adapter shape follows the probe |
| M8 | yes | one entry per existing site, listed in §6 Edit Sites | — |
| M9 | no | — | live suite |
| M10 | yes | CLI flags and report fields fixed in the skeleton | — |

### Module 0: Live capability probe
- **Path**: `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` (new)
- **Responsibility**: Probes C1, C2 and A; writes the verdict JSON; captures a redacted `agy 1.5.24` stream as
  `packages/ai-parrot/tests/flows/dev_loop/fixtures/agy_1_5_24_usage.jsonl`.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py  (new)
  pytestmark = [pytest.mark.live, pytest.mark.skipif(os.environ.get("PARROT_TEST_LIVE_ANTIGRAVITY") != "1", reason=...)]
  # The skipif reads os.environ ONLY. No navconfig read, provider import, subprocess or network at import/collection.

  def _verdict_path(tmp_path: Path) -> Path:
      """Path from PARROT_LIVE_ANTIGRAVITY_REPORT, else tmp_path / 'probe-verdict.json'."""

  async def test_probe_c1_local_function_tools(tmp_path: Path) -> None:
      """Records c1_local_tools = supported | unsupported | error for environment=None and 'remote'."""

  async def test_probe_c2_remote_sandbox_roundtrip(tmp_path: Path) -> None:
      """Records listing completeness, listing scope, hash source (listing | download) and cleanup result."""

  async def test_probe_a_agy_stream(tmp_path: Path) -> None:
      """Installs the managed hook in the temp repo, passes _require_agy_hooks, records usage/cost keys seen."""
  ```
  Verdict keys: `c1_local_tools`, `c2_remote_sync`, `c2_listing_complete`, `c2_listing_scope`, `c2_hash_source`,
  `agy_version`, `agy_usage_keys`, `agy_cost_keys`, `enabled_tools`, `thinking_level_honoured`, `recorded_at`.
  Default models: `PARROT_LIVE_ANTIGRAVITY_API_MODEL` → `gemini-4-neon`, `PARROT_LIVE_AGY_MODEL` → `gemini-4-neon-medium`.

### Module 1: Cost provenance schema
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py`
- **Responsibility**: Nullable cost, provenance and coverage on `AttemptTelemetry` and `SeatUsageSummary`.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # models/telemetry.py  (modifies :43)
  CostSource = Literal["provider", "pricing_table_estimate", "quota/unavailable", "unavailable", "mixed"]
  CostCoverage = Literal["model_tokens_only", "total_reported", "partial", "unknown"]

  class AttemptTelemetry(BaseModel):  # verified: models/telemetry.py:43
      total_cost_usd: Optional[float] = Field(None, ge=0)
      cost_source: CostSource = "unavailable"
      cost_coverage: CostCoverage = "unknown"

  # session_state.py  (modifies :426)
  class SeatUsageSummary(_Frozen):  # verified: session_state.py:426
      cost_source: str = "unavailable"
      cost_coverage: str = "unknown"
  ```

### Module 2: Cost transport & attribution
- **Path**: `sdd_coder/engine.py`, `sdd_coder/telemetry.py`, `sdd_coder/summary.py` (all under
  `packages/ai-parrot/src/parrot/flows/dev_loop/`)
- **Responsibility**: Copy terminal cost fields into `AttemptRecord.usage`; project them onto `AttemptUsageRow`;
  aggregate per seat; fix `dispatch_kind`; provide the report projection.
- **Depends on**: Module 1.
- **Interface Skeleton**:
  ```python
  # sdd_coder/engine.py
  class AttemptTelemetryCollector:  # verified: engine.py:290
      def record(self) -> AttemptRecord:  # verified: engine.py:354
          """Unchanged signature. Adds: when telemetry.total_cost_usd is not None it REPLACES
          usage['total_cost_usd'] (same consumption — never summed with the DispatchCompleted value) and
          sets usage['cost_source'/'cost_coverage'] from telemetry. When only DispatchCompleted supplied a
          cost: cost_source='provider', cost_coverage='unknown'. When telemetry exists without a cost: its
          source/coverage are still copied. No telemetry and no cost: 'unavailable' / 'unknown'."""

  class SddCoderEngine:
      def _usage_attribution_for(...) -> UsageAttribution:  # verified: engine.py:3668
          """dispatch_kind: 'sdk' for claude, claude-code, google_antigravity; 'cli' for codex,
          google_coding, gemini; 'in-process' otherwise."""

  # sdd_coder/telemetry.py
  class AttemptUsageRow(BaseModel):  # verified: sdd_coder/telemetry.py:43
      total_cost_usd: Optional[float] = None
      cost_source: str = Field("unavailable", max_length=32)
      cost_coverage: str = Field("unknown", max_length=32)

  def measurement_projection(row: AttemptUsageRow) -> Dict[str, Any]:
      """Report-boundary mapping: wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source,
      cost_coverage, backend, configured_model, resolved_model, turns, outcome (= row.terminal).
      Absent values stay None; nothing is defaulted to 0."""

  # sdd_coder/summary.py
  def _fold_cost(acc: dict, usage: Mapping[str, Any]) -> None:
      """Fold one attempt's cost into a seat accumulator per §7 'Cost aggregation rules'."""
  ```
  `build_attempt_row` (verified: `sdd_coder/telemetry.py:163`) reads the three keys from `record.usage` with
  `.get()` so journals written before this feature still load. `MAX_LINE_BYTES = 8192` is unchanged.

### Module 3: `AgyUsageCodec`
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py` (new)
- **Responsibility**: Fold an `agy` stream-json event stream into one terminal usage observation. Leaf module, no
  provider SDK import.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # dispatchers/agy_usage.py  (new) — mirrors CodexUsageCodec, verified: dispatchers/codex_usage.py:14
  class AgyUsageCodec:
      """Fold agy stream-json events into one usage observation. Never fabricates 0 tokens or $0.00."""
      def observe(self, event: dict[str, Any]) -> None:
          """Fold one event; the last usage observation wins. Tool/step payload subtrees are opaque."""
      def result(self) -> Optional[CompletionUsage]:
          """Terminal usage, or None when the stream reported none."""
      @property
      def source_cost_usd(self) -> Optional[float]:
          """Provider-reported cost when the stream carries one, else None."""
      @property
      def resolved_model(self) -> str:
          """Model named by the stream ('' when absent)."""
      @property
      def turns(self) -> int:
          """Turn count from the terminal result event (0 when absent)."""
      def cost_fields(self) -> tuple[Optional[float], str, str]:
          """(total_cost_usd, cost_source, cost_coverage): ('provider', 'unknown') when the stream reports a
          cost; otherwise (None, 'quota/unavailable', 'unknown'). Never a pricing-table estimate: model-token
          pricing is not the CLI account's charge."""
  ```

### Module 4: `google_coding` hardening
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py`,
  `packages/ai-parrot/src/parrot/flows/dev_loop/_subagent_defs.py`
- **Responsibility**: Preflight, unattended environment, usage event, terminal telemetry, Antigravity prompt.
- **Depends on**: Module 1, Module 3.
- **Interface Skeleton**:
  ```python
  # dispatchers/google_coding.py
  class GoogleCodingDispatcher:  # verified: google_coding.py:264
      def set_event_registry_resolver(self, resolver: Callable[[str], Optional[Any]]) -> None:
          """Same contract as CodexCodeDispatcher (verified: codex.py:300)."""

      def _preflight_agy(self, cwd: str, profile: GoogleCodingDispatchProfile) -> None:
          """Fail closed BEFORE any process starts. Order: (1) require_official_agy(resolved binary) —
          always; (2) _require_agy_hooks(Path(cwd)) — when profile.dangerously_skip_permissions.
          LaunchError is re-raised as DispatchExecutionError carrying the checkout path and the remedy.
          A valid hook in the main checkout does not satisfy this for a different cwd.
          feature_launcher is imported inside this method."""

      async def _create_process(self, command, cwd, env=None) -> Any:  # verified: google_coding.py:629
          """Unchanged signature. The child environment is agy_environment({**os.environ, **env},
          unattended=True) (verified: feature_launcher.py:1069), which sets PARROT_SDD_AGY_UNATTENDED=1."""

      async def _emit_usage_event(self, codec: AgyUsageCodec, *, run_id: str, node_id: str,
                                  profile: GoogleCodingDispatchProfile, duration_ms: float) -> None:
          """One fail-open AfterClientCallEvent per agy process (shape verified: codex.py:786-827),
          client_name='agy', source_type='dispatcher', pricing_policy='subscription' unless the stream
          reports a billed cost."""

      def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None:
          """Hand terminal telemetry to the bound session host's optional on_attempt_telemetry
          (same contract as LLMCodeDispatcher._emit_attempt_telemetry, verified: llm.py:744)."""

  # _subagent_defs.py
  def load_subagent_definition(name: str, *, host: Literal["claude", "google"] = "claude") -> str:
      """verified: _subagent_defs.py:91. host='google' reads the packaged Antigravity prompt
      parrot/sdd/_assets/agents/agents/<name>/agent.md; raises FileNotFoundError when that host has no
      prompt for the name. Default keeps every existing caller unchanged."""
  ```
  `dispatch()` (verified: `google_coding.py:338`) calls `_preflight_agy` before `_materialize_json_schema`, feeds
  every parsed stdout event to the codec inside `_stream_stdout_events`, and emits the usage event and the terminal
  telemetry in its `finally` — success, non-zero exit, timeout and output-validation failure alike.
  `_build_agy_prompt` (verified: `google_coding.py:548`) passes `host="google"` when `profile.subagent == "sdd-coder"`.

### Module 5: Remote manifest & diff
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/antigravity_remote.py` (new)
- **Responsibility**: Pure, SDK-free manifest construction and fail-closed diff validation for the remote bridge.
- **Depends on**: existing code only.
- **Interface Skeleton**:
  ```python
  # dispatchers/antigravity_remote.py  (new)
  PROJECT_ROOT: str = "project"
  SCRATCH_ROOT: str = "scratch"      # sibling of PROJECT_ROOT; never overlaps it

  class RemoteFidelityError(DispatchExecutionError):  # verified: dispatchers/_shared.py
      """A remote change the bridge must not apply. `code` is one of: undeclared_change,
      readonly_modified, readonly_deleted, protected_path, unsafe_path, unsupported_deletion,
      incomplete_listing, limit_exceeded, unverifiable_hash."""

  class RemoteEntry(BaseModel):
      path: str          # normalized, POSIX, relative to PROJECT_ROOT
      sha256: str
      size: int
      writable: bool
      kind: Literal["file", "link", "other"] = "file"

  class RemoteManifest(BaseModel):
      entries: Dict[str, RemoteEntry]

  class RemoteDiff(BaseModel):
      added: List[str]
      modified: List[str]
      deleted: List[str]

  def build_baseline(cwd: str, *, writable: Sequence[str], read_only: Sequence[str]) -> RemoteManifest:
      """Hash existing files under cwd. writable = the task's declared files; read_only = contract files.
      Rejects a path that escapes cwd or resolves through a link."""

  def diff_manifests(baseline: RemoteManifest, remote: RemoteManifest) -> RemoteDiff:
      """Additions, modifications (by sha256) and deletions under PROJECT_ROOT. Scratch entries are ignored."""

  def validate_remote_diff(diff: RemoteDiff, baseline: RemoteManifest, remote: RemoteManifest, *,
                           writable: Sequence[str], max_files: int, max_bytes: int) -> List[str]:
      """Return the paths safe to apply, or raise RemoteFidelityError. Checked in this order, before any
      download is selected: limits → unsafe paths/links → protected paths (sdd/, .git/, .sdd-coder/) →
      read-only modified/deleted → undeclared additions/modifications → deletions (always
      unsupported_deletion)."""
  ```

### Module 6: `google_antigravity` dispatcher (remote_sync)
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py` (new),
  `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` (new),
  `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py`
- **Responsibility**: The API seat over the remote sandbox, with terminal telemetry and cost provenance.
- **Depends on**: Module 0 (verdict), Module 1, Module 5.
- **Interface Skeleton**:
  ```python
  # models/google_antigravity.py  (new)
  class GoogleAntigravityDispatchProfile(LLMCodeDispatchProfile):  # verified: models/llm.py:10
      """Profile for the antigravity-preview-09-2026 managed-agent seat."""
      llm: str = "google_antigravity:gemini-4-carbon"
      bridge_mode: Literal["remote_sync", "local_tools"] = "remote_sync"
      thinking_level: Optional[str] = None   # roster effort; validated per model by GeminiClient
      max_remote_files: int = Field(default=2000, ge=1, le=20000)
      max_remote_bytes: int = Field(default=20_000_000, ge=1)

  # dispatchers/google_antigravity.py  (new)
  class GoogleAntigravityDispatcher(LLMCodeDispatcher):  # verified: dispatchers/llm.py:89
      """sdd-coder seat over GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)."""

      def __init__(self, *, max_concurrent: int, redis_url: str, stream_ttl_seconds: int) -> None:
          """client_factory = self._create_gemini_client (pattern verified: google_compat.py:22-28)."""

      def _create_gemini_client(self, llm: str, *, model_args: Optional[Dict[str, Any]] = None, **kwargs: Any) -> Any:
          """Build GeminiClient(model=<model of llm>, thinking_level=kwargs.get('thinking_level')). The parrot.clients.google import lives INSIDE this
          method (FEAT-523). Raises DispatchExecutionError naming the valid Gemini4Model ids on an invalid
          model."""

      def _create_client(self, profile: GoogleAntigravityDispatchProfile, *, run_id: Optional[str] = None) -> Any:
          """verified: llm.py:1065 (overridden). Calls the factory with thinking_level=profile.thinking_level
          and repeats the registry injection of llm.py:1083-1086. A level the model does not accept
          (ValueError from GeminiClient.__init__, verified: gemini4.py:117-121) becomes
          DispatchExecutionError naming the model."""

      async def _dispatch_loop(self, *, brief, profile, output_model, run_id, node_id, stream_key, cwd) -> T:
          """verified: llm.py:302 (overridden). Under usage_attribution(run_id, node_id): create the client
          through _create_client (registry injection verified: llm.py:1083-1086), run the bridge named by
          profile.bridge_mode, validate output_model from the final text, publish dispatch.completed, and
          emit AttemptTelemetry in `finally` on every exit path. Emits NO AfterClientCallEvent itself: the
          client's _lifecycle already does (verified: gemini4_runtime.py:898-949)."""

      async def _run_remote_sync(self, client: Any, *, prompt: str, profile: GoogleAntigravityDispatchProfile,
                                 cwd: str, writable: Sequence[str], read_only: Sequence[str]) -> AIMessage:
          """create_environment → upload baseline under PROJECT_ROOT → run_managed_agent(environment_id=…)
          → list_environment_files(strict=True) → build the remote manifest (hash source per the probe
          verdict) → validate_remote_diff → download and write ONLY the returned paths under cwd, each
          checked again for local containment. delete_environment runs in a shielded `finally` with a
          bounded timeout; a cleanup failure is logged and never masks the primary exception."""

      @staticmethod
      def _cost_fields(message: AIMessage) -> tuple[Optional[float], str, str]:
          """(usage.estimated_cost, 'pricing_table_estimate', 'model_tokens_only') when the client computed
          a cost; (None, 'unavailable', 'unknown') when usage is absent; coverage 'partial' when only one
          token counter was reported."""

  # packages/ai-parrot-client-google/.../gemini4_agents.py  (modifies :404)
  async def list_environment_files(self, environment_id: str, *, strict: bool = False) -> List[Dict[str, Any]]:
      """strict=True raises RuntimeError when the page cap (_MAX_FILE_PAGES) is reached instead of
      returning a truncated list. Default behaviour is unchanged."""
  ```
  `writable` comes from `parse_task_files` (verified: `sdd_coder/fidelity.py:41`) over the task file named by the
  brief; `read_only` is the task file itself plus the spec it names.

### Module 7: `local_tools` bridge (conditional)
- **Path**: `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py`
- **Responsibility**: Foreground managed-agent run whose function tools execute in the local sub-worktree.
- **Depends on**: Module 6, and `c1_local_tools == "supported"` in the probe verdict. With any other verdict this
  module is **not built**: the task closes with that reason and `bridge_mode` keeps `remote_sync` as its only
  working value (a `local_tools` request raises `DispatchExecutionError`).
- **Interface Skeleton**:
  ```python
  class GoogleAntigravityDispatcher(LLMCodeDispatcher):
      async def _run_local_tools(self, client: Any, *, prompt: str, profile: GoogleAntigravityDispatchProfile,
                                 cwd: str, output_model: Type[BaseModel]) -> AIMessage:
          """run_managed_agent(prompt, tools=<adapters>) in foreground. Each adapter exposes one schema from
          _tool_schemas (verified: llm.py:1343) and delegates to self._run_tool(tool_name=…, tool_args=…,
          cwd=cwd, profile=profile) (verified: llm.py:1525), so every cwd-confinement and validation guard
          of the in-process seats applies unchanged."""
  ```

### Module 8: Seat wiring, examples, docs
- **Path**: `models/base.py`, `models/__init__.py`, `dispatchers/__init__.py`, `agent_builder.py`, `catalog.py`,
  `sdd_coder/roster.py`, `sdd_coder/effort.py` (under `packages/ai-parrot/src/parrot/flows/dev_loop/`), `examples/sdd-coder-mcp.yaml`,
  `docs/sdd/AGY.md`
- **Responsibility**: Register the backend everywhere a backend is enumerated; refuse the snap at probe time.
- **Depends on**: Module 4, Module 6.
- **Interface Skeleton**:
  ```python
  # models/base.py :429 — add "google_antigravity" to DevAgentBackend. JudgeBackend (:985) is NOT touched.

  # agent_builder.py — new branch in build_dispatcher (verified: agent_builder.py:173)
  #   if spec.agent == "google_antigravity":
  #       model = spec.model or config_getter("DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL", "gemini-4-carbon")
  #       profile = GoogleAntigravityDispatchProfile(
  #           llm=f"google_antigravity:{model}",        # the profile carries `llm`, not `model`
  #           max_turns=llm_max_turns,                  # verified: agent_builder.py:213
  #           bridge_mode=config_getter("DEV_LOOP_GOOGLE_ANTIGRAVITY_BRIDGE", "remote_sync"))
  #       dispatcher = GoogleAntigravityDispatcher(**common)

  # sdd_coder/roster.py
  #   _KEY_RULES["google_antigravity"] = ("GEMINI_API_KEY", "GOOGLE_API_KEY")        # :20
  #   RosterProbe._probe_one: for backend "google_coding", after the PATH lookup (:99), a binary for which
  #   agy_is_snap(Path(found)) is true makes the seat unavailable with a reason naming OFFICIAL_AGY_INSTALL.

  # sdd_coder/effort.py :13 — EFFORT_FIELD_BY_BACKEND["google_antigravity"] = "thinking_level".
  #   apply_effort_to_profile (verified: effort.py:118) then writes the seat/strong-model effort into the
  #   profile unchanged; the field is a free str, so the per-model check happens in GeminiClient.

  # examples/sdd-coder-mcp.yaml — roster seats for both backends; strong_models gains
  #   {canonical_model: gemini-4-neon, backend: google_antigravity, model: gemini-4-neon} and
  #   {canonical_model: gemini-4-neon, backend: google_coding, model: gemini-4-neon-high}.

  # catalog.py — new BackendInfo(id="google_antigravity", transport="api", roles=("development",),
  #   model_env="DEV_LOOP_GOOGLE_ANTIGRAVITY_MODEL", default_model="gemini-4-carbon",
  #   models=("gemini-4-carbon", "gemini-4-neon", "gemini-4-hydrogen"), requires="GEMINI_API_KEY or GOOGLE_API_KEY");
  #   google_coding.models refreshed from `agy models` (ids recorded by the task, see §7).
  ```

### Module 9: Live E2E suite
- **Path**: `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py`
- **Responsibility**: Tier 1 — the full toolkit lifecycle per enabled Antigravity backend in a `tmp_path` repo.
- **Depends on**: Module 0, Module 2, Module 8.
- **Interface Skeleton**:
  ```python
  @pytest.mark.parametrize("backend", ["google_antigravity", "google_coding"])
  async def test_sdd_coder_lifecycle_live(backend: str, tmp_path: Path) -> None:
      """coder_begin_execution → coder_plan → coder_run_chunk → coder_wait → fidelity + lint → coder_merge →
      coder_cleanup → coder_end_execution on a one-task mini feature (real code + a passing pytest).
      Skips, after opt-in, when the backend's prerequisite (API key / official agy) is absent. An auth,
      network or protocol failure during an attempted run FAILS the test."""

  async def test_both_antigravity_seats_in_one_roster_live(tmp_path: Path) -> None:
      """Two tasks, two seats, one wave; both merge."""
  ```

### Module 10: MCP verification script
- **Path**: `scripts/sdd/verify_antigravity_coder_live.py` (new)
- **Responsibility**: Tier 2 — launch a real `parrot mcp-local sdd-coder` server over stdio with a temporary roster
  and drive the worker's tool sequence against a disposable repository; write JSON + Markdown reports.
- **Depends on**: Module 2, Module 8.
- **Interface Skeleton**:
  ```python
  # scripts/sdd/verify_antigravity_coder_live.py  (new)
  def build_parser() -> argparse.ArgumentParser:
      """--backend google_antigravity|google_coding|both (default both); --native-agy (optional parity probe);
      --out DIR (default artifacts/logs); --keep (keep the disposable repo)."""

  def provision_repo(root: Path, *, with_agy_hook: bool) -> Path:
      """git init a mini feature (spec, 1–2 tasks, per-spec index). with_agy_hook runs
      `parrot sdd install --host google --portable --path <root>` and verifies the hook with
      _require_agy_hooks before returning."""

  async def run_backend(repo: Path, backend: str) -> Dict[str, Any]:
      """Start the server with stdio_client, call the coder_* tools in worker order, return one report row
      built with measurement_projection plus outcome and tests_passed."""

  def write_reports(rows: Sequence[Mapping[str, Any]], out: Path) -> tuple[Path, Path]:
      """Write <out>/antigravity-coder-<ts>.json and .md. Estimates and partial totals are labelled; the
      pricing-table sha256 and the excluded charge categories (tool usage) accompany every estimate."""

  def main(argv: Optional[Sequence[str]] = None) -> int:
      """Exit 0 when every requested backend merged; 1 otherwise; 2 on a missing prerequisite."""
  ```

---

## 4. Test Specification

### Unit Tests

| Test | Module | Description |
|---|---|---|
| `test_attempt_telemetry_cost_defaults` | M1 | Legacy payload without cost keys validates to `None` / `unavailable` / `unknown` |
| `test_collector_copies_terminal_cost` | M2 | Success, failure-after-usage and cancellation each land cost + source + coverage in `AttemptRecord.usage` |
| `test_collector_does_not_double_count` | M2 | `DispatchCompleted` cost + terminal telemetry cost for one attempt → one value |
| `test_completion_only_cost_is_provider_unknown` | M2 | Older dispatcher path: `provider` / `unknown` |
| `test_legacy_journal_row_loads` | M2 | A journal without the new keys builds a row with nullable defaults |
| `test_fold_cost_mixed_and_partial` | M2 | Known + unknown → `partial`; differing sources → `mixed`; all unknown → `None` |
| `test_row_fits_line_budget` | M2 | A full row with a 101-turn series stays within `MAX_LINE_BYTES` |
| `test_measurement_projection_keeps_nulls` | M2 | No value is turned into `0` |
| `test_usage_attribution_dispatch_kind` | M2 | `google_coding`/`gemini` → `cli`; `google_antigravity` → `sdk` |
| `test_agy_codec_usage_present` | M3 | Usage keys in a terminal event are extracted |
| `test_agy_codec_usage_absent` | M3 | No usage → `result() is None`, cost `(None, "quota/unavailable", "unknown")` |
| `test_agy_codec_ignores_tool_payload_usage` | M3 | A `usage` key inside tool output is not taken |
| `test_agy_codec_fixture_1_5_24` | M3 | The captured M0 stream parses (added once the fixture exists) |
| `test_preflight_missing_hook_no_process` | M4 | Absent hook in `cwd` → `DispatchExecutionError`, `_create_process` never called |
| `test_preflight_stale_hook_no_process` | M4 | Stale matcher → same |
| `test_preflight_unrunnable_hook_no_process` | M4 | Unrunnable command → same |
| `test_main_checkout_hook_does_not_mask_attempt` | M4 | Valid hook elsewhere, broken hook in `cwd` → refused |
| `test_preflight_refuses_snap` | M4 | Snap binary → refused with the official install command |
| `test_unattended_env_set` | M4 | Child env carries `PARROT_SDD_AGY_UNATTENDED=1` |
| `test_usage_event_emitted_once` | M4 | One `AfterClientCallEvent` per process, on success and on non-zero exit |
| `test_terminal_telemetry_on_every_exit` | M4 | Success, failure, timeout, invalid output each call `on_attempt_telemetry` once |
| `test_sdd_coder_prompt_is_agy_native` | M4 | Prompt for `sdd-coder` comes from the Antigravity asset |
| `test_validate_diff_readonly_modified` | M5 | Contract-file edit blocks everything, including the valid target edit |
| `test_validate_diff_readonly_deleted` | M5 | Contract-file deletion blocks everything |
| `test_validate_diff_undeclared_addition` | M5 | Undeclared file blocks everything |
| `test_validate_diff_scratch_allowed` | M5 | Files under the scratch root are ignored |
| `test_validate_diff_scratch_link_rejected` | M5 | A link from scratch into the project is `unsafe_path` |
| `test_validate_diff_limits` | M5 | File-count / byte limit → `limit_exceeded` |
| `test_validate_diff_deletion_unsupported` | M5 | Declared deletion → `unsupported_deletion` |
| `test_remote_sync_incomplete_listing_blocks` | M6 | `strict` listing error → nothing downloaded, nothing written |
| `test_remote_sync_cleanup_on_failure` | M6 | Environment is deleted when the agent call raises; cleanup error does not mask it |
| `test_no_duplicate_usage_event` | M6 | One client call → one `AfterClientCallEvent` on the injected registry |
| `test_antigravity_cost_fields` | M6 | Estimate → `pricing_table_estimate`/`model_tokens_only`; absent usage → `None` |
| `test_provider_import_is_lazy` | M6 | Importing `parrot.flows.dev_loop.dispatchers` does not import `parrot.clients.google` |
| `test_list_environment_files_strict` | M6 | Page cap reached → raises with `strict=True`, returns with default |
| `test_invalid_thinking_level_fails_dispatch` | M6 | A level the model rejects → `DispatchExecutionError`, no agent call |
| `test_local_tools_delegate_to_run_tool` | M7 | Adapter calls reach `_run_tool` with the dispatch `cwd` (only if M7 is built) |
| `test_build_dispatcher_google_antigravity` | M8 | Returns the dispatcher + profile with the configured model and bridge |
| `test_roster_key_rule_google_antigravity` | M8 | Seat unavailable without either key, with the reason |
| `test_roster_refuses_snap_agy` | M8 | Snap `agy` → seat unavailable, never raises |
| `test_effort_applies_thinking_level` | M8 | Seat and strong-model effort land in `profile.thinking_level` for `google_antigravity` |
| `test_judge_backend_unchanged` | M8 | `google_antigravity` is rejected as a judge |
| `test_write_reports_labels_estimates` | M10 | Partial and estimated costs are labelled, never shown as the billed total |

File placement: M1/M2 → `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py`;
M3 → `tests/flows/dev_loop/test_agy_usage_codec.py`; M4 preflight + live-opt-in guards →
`tests/flows/dev_loop/test_antigravity_review_guards.py`, the rest of M4 → existing
`test_google_coding_dispatcher.py`; M5 → `test_antigravity_remote_manifest.py`; M6/M7 →
`test_google_antigravity_dispatcher.py`; M8 → existing `test_agent_builder.py`, `test_catalog.py`,
`sdd_coder/test_roster.py`, `sdd_coder/test_effort.py`; M10 → `test_verify_antigravity_script.py`.

### Integration Tests

| Test | Description |
|---|---|
| `test_live_gate_skips_without_flag` | With credentials and `agy` discoverable but the flag unset or `0`, plain `pytest` and `pytest -m live` skip the live module; no provider is constructed and no process starts (in `test_antigravity_review_guards.py`, runs the module in a subprocess) |
| `test_live_collection_is_offline` | Collecting the live module with the flag `1` performs no network or subprocess activity |
| `test_cost_round_trip_journal_jsonl_summary` | Terminal telemetry → collector → journal → JSONL row → seat summary → projection, for success / failure / cancellation |
| `test_sdd_coder_lifecycle_live[...]` | Live Tier 1 (opt-in only; not part of the Validation Contract) |

### Validation Contract

tests:
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py
- packages/ai-parrot/tests/flows/dev_loop/test_agy_usage_codec.py
- packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py
- packages/ai-parrot/tests/flows/dev_loop/test_antigravity_remote_manifest.py
- packages/ai-parrot/tests/flows/dev_loop/test_google_antigravity_dispatcher.py
- packages/ai-parrot/tests/flows/dev_loop/test_verify_antigravity_script.py
- packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py
- packages/ai-parrot/tests/flows/dev_loop/test_agent_builder.py
- packages/ai-parrot/tests/flows/dev_loop/test_catalog.py
- packages/ai-parrot/tests/flows/dev_loop/test_attempt_telemetry_models.py
- packages/ai-parrot/tests/flows/dev_loop/test_cli_dispatcher_usage_events.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_roster.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_effort.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_summary.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_telemetry.py
- packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_engine_usage_attribution.py
markers: none

### Test Data / Fixtures

```python
@pytest.fixture
def agy_checkout(tmp_path: Path) -> Path:
    """A git repo under tmp_path with .agents/hooks.json + scripts/sdd/agy_hook.sh in the 'launcher' form."""

@pytest.fixture
def fake_environments() -> "FakeGeminiEnvironments":
    """In-memory stand-in for create/upload/list/download/delete, able to inject: a contract-file edit, a
    contract-file deletion, an undeclared addition, a scratch link, a truncated listing."""
```
`fixtures/agy_1_5_24_usage.jsonl` — redacted stream captured by M0.

---

## 5. Acceptance Criteria

- [ ] **AC-1** `test_antigravity_live.py` skips before any provider construction, credential read, subprocess or
      network call unless `PARROT_TEST_LIVE_ANTIGRAVITY == "1"`; `-m live` alone does not enable it.
- [ ] **AC-2** After opt-in, a missing API key or official `agy` yields a prerequisite skip; an auth, network or
      protocol failure during an attempted probe is a test failure. The probe writes the verdict file with every
      key listed in §3 M0.
- [ ] **AC-3** `backend: google_antigravity` is accepted by `DevAgentBackend`, `build_dispatcher`, `RosterProbe`
      and `catalog`, and rejected by `JudgeBackend`.
- [ ] **AC-4** No `agy` process starts when the hook in the attempt checkout is absent, stale or unrunnable, or
      when `agy` is the community snap; the error names the checkout and the remedy.
- [ ] **AC-5** `RosterProbe` reports a snap `agy` seat as unavailable with the official install command and never
      raises.
- [ ] **AC-6** `google_coding` emits exactly one `AfterClientCallEvent` per process and one terminal
      `AttemptTelemetry` on every exit path; missing usage or cost is `None` with `cost_source="quota/unavailable"`.
- [ ] **AC-7** The `agy` child environment carries `PARROT_SDD_AGY_UNATTENDED=1`; the `sdd-coder` prompt sent to
      `agy` is the Antigravity one.
- [ ] **AC-8** `google_antigravity` emits no duplicate usage event; importing
      `parrot.flows.dev_loop.dispatchers` does not import `google.genai` or `parrot.clients.google`.
- [ ] **AC-9** Cost, `cost_source` and `cost_coverage` survive collector → journal → JSONL → seat summary → MCP /
      report for success, failure-after-usage and cancellation; journals written before this feature still load.
- [ ] **AC-10** Seat totals with a missing attempt cost or differing coverage are `partial`; mixed provenance is
      `mixed`; all-unknown stays `null`. No report or summary presents an estimate or a partial subtotal as the
      billed total.
- [ ] **AC-11** `dispatch_kind` is `cli` for `google_coding` and `gemini`, `sdk` for `google_antigravity`.
- [ ] **AC-12** In `remote_sync`, a modified or deleted contract file, an undeclared addition, an unsafe link, an
      exceeded limit or an incomplete listing blocks **all** local application, before download filtering; the
      remote environment is deleted on every exit path.
- [ ] **AC-13** `local_tools` exists only if the verdict records C1 as supported; otherwise requesting it raises a
      clear error.
- [ ] **AC-14** With opt-in and prerequisites present, the live suite merges a real code + pytest task per backend
      and a two-seat roster run merges both tasks; each row carries the six measurement fields.
- [ ] **AC-15** `scripts/sdd/verify_antigravity_coder_live.py --backend both` runs against a real
      `parrot mcp-local sdd-coder` server over stdio and writes JSON + Markdown reports under `artifacts/logs/`.
- [ ] **AC-16** `examples/sdd-coder-mcp.yaml` shows both Antigravity seats in the roster and in
      `complexity.strong_models`, and the corrected `google_coding` effort range (`low|medium|high|xhigh|max`); `docs/sdd/AGY.md` documents guarded `google_coding` attempts as a
      supported unattended entry point under the same hook preflight.
- [ ] **AC-17** No attempt is aborted because of cost.
- [ ] **AC-18** A roster or strong-model `effort` on a `google_antigravity` seat reaches `GeminiClient` as
      `thinking_level`; a level the model does not accept fails the dispatch with a clear error before any
      agent call.
- [ ] All Validation Contract tests pass.
- [ ] Documentation pages declared in §10 exist under `wiki/` (`parrot sdd techwiki check`).
- [ ] No breaking changes to existing public API (`load_subagent_definition`, `list_environment_files`,
      `AttemptTelemetry`, `SeatUsageSummary`, `AttemptUsageRow` keep their defaults).
- [ ] No public symbol, file or dependency beyond §3 Interface Skeletons, §6 Edit Sites and §7 External
      Dependencies (the §3 Necessity Ladder holds).

---

## 6. Codebase Contract

> **CRITICAL — Anti-Hallucination Anchor.** Verified against `dev` at `1f699a1e76` on 2026-12-04.

Path prefixes: `DL` = `packages/ai-parrot/src/parrot/flows/dev_loop`, `GC` =
`packages/ai-parrot-client-google/src/parrot/clients/google`.

### Verified Imports

```python
from parrot.flows.dev_loop.dispatchers import GoogleCodingDispatcher            # DL/dispatchers/__init__.py:26
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher             # DL/dispatchers/llm.py:89
from parrot.flows.dev_loop.dispatchers.google_compat import GoogleCompatCodeDispatcher  # DL/dispatchers/google_compat.py:19
from parrot.flows.dev_loop.dispatchers.codex_usage import CodexUsageCodec       # DL/dispatchers/codex_usage.py:14
from parrot.flows.dev_loop.dispatchers._shared import (                         # used at DL/dispatchers/google_coding.py:32-42
    _SESSION_HOST_CTX, _apply_to_session_host, bind_labels, normalize_payload,
    DispatchExecutionError, DispatchOutputValidationError,
)
from parrot.flows.dev_loop.models import GoogleCodingDispatchProfile            # DL/models/__init__.py:75-77
from parrot.flows.dev_loop.models.llm import LLMCodeDispatchProfile             # DL/models/llm.py:10
from parrot.flows.dev_loop.models.telemetry import AttemptTelemetry, TurnUsage  # DL/models/telemetry.py:27,43
from parrot.flows.dev_loop.agent_builder import build_dispatcher                # DL/agent_builder.py:173
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe                  # DL/sdd_coder/roster.py:27
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine, AttemptTelemetryCollector  # DL/sdd_coder/engine.py:464,290
from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit             # DL/sdd_coder/toolkit.py:81
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow, build_attempt_row  # DL/sdd_coder/telemetry.py:43,163
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats         # DL/sdd_coder/summary.py:70
from parrot.flows.dev_loop.sdd_coder.fidelity import parse_task_files           # DL/sdd_coder/fidelity.py:41
from parrot.flows.dev_loop.feature_launcher import (                            # DL/feature_launcher.py
    OFFICIAL_AGY_INSTALL, agy_is_snap, require_official_agy, agy_environment,   # :313, :333, :368, :1069
    AGY_UNATTENDED_ENV, _require_agy_hooks, LaunchError,                        # :1065, :1125
)
from parrot.flows.dev_loop._subagent_defs import load_subagent_definition       # DL/_subagent_defs.py:91
from parrot.observability.context import usage_attribution                      # used at DL/dispatchers/llm.py:63
from parrot.core.events.lifecycle.events.client import AfterClientCallEvent     # used at DL/dispatchers/codex.py:27
from parrot.models.basic import CompletionUsage                                 # used at DL/dispatchers/codex_usage.py:11
# Lazy only (never at module top level in packages/ai-parrot):
from parrot.clients.google import GeminiClient                                  # GC/gemini4.py:74
from parrot.clients.google.models import Gemini4Model, ManagedAgent             # GC/models.py:116,124
from parrot.clients.google.gemini4_io import EnvironmentConfig, EnvironmentSource, ManagedAgentConfig  # GC/gemini4_io.py:84,67,108
from mcp import ClientSession, StdioServerParameters                            # script only; packages/ai-parrot/pyproject.toml:475
from mcp.client.stdio import stdio_client                                       # imports in the shared venv (checked 2026-12-04)
```

### Existing Class Signatures

```python
# DL/dispatchers/llm.py
class LLMCodeDispatcher:                                                        # :89
    def __init__(self, *, max_concurrent: int, redis_url: str, stream_ttl_seconds: int,
                 client_factory: Callable[..., Any] = LLMFactory.create) -> None                # :98
    def set_event_registry_resolver(self, resolver) -> None                                     # :121
    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd,
                       session_host=None, labels=None) -> T                                     # :167
    async def _dispatch_loop(self, *, brief, profile, output_model, run_id, node_id, stream_key, cwd) -> T  # :302
    def _emit_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None                      # :744
    def _create_client(self, profile, *, run_id: Optional[str] = None) -> Any                   # :1065  (injects client._events_registry at :1086)
    def _initial_messages(...)                                                                  # :1110
    def _tool_schemas(self, output_model) -> List[Dict[str, Any]]                               # :1343
    async def _run_tool(self, *, tool_name: str, tool_args: Dict[str, Any], cwd: str, profile) -> Dict[str, Any]  # :1525
    def _enforce_cwd_under_worktree_base(self, cwd: str) -> None                                # :2393

# DL/dispatchers/google_coding.py
class GoogleCodingDispatcher:                                                   # :264
    def __init__(self, *, max_concurrent: int, redis_url: str, stream_ttl_seconds: int, agy_bin: str = "agy") -> None  # :274
    async def dispatch(self, *, brief, profile, output_model, run_id, node_id, cwd, session_host=None, labels=None) -> T  # :338
    def _build_command(self, *, profile, schema_path: str, prompt: str) -> List[str]            # :517
    def _build_agy_prompt(self, profile, brief, output_model, *, cwd: str = "") -> str          # :548
    async def _create_process(self, command, cwd, env=None) -> Any                              # :629
    async def _stream_stdout_events(self, stdout, *, stream_key, run_id, node_id, experience=None)  # :656
    def _parse_and_validate_result(self, result_data, assistant_text, output_model) -> T        # :854

# DL/dispatchers/codex.py
class CodexCodeDispatcher:
    def set_event_registry_resolver(self, resolver) -> None                                     # :300
    async def _emit_usage_event(self, codec, *, run_id, node_id, profile, duration_ms) -> None  # :786

# DL/models/google_coding.py
class GoogleCodingDispatchProfile(BaseModel):                                   # :15
    subagent: Literal[..., "sdd-coder"] = "sdd-worker"; model: str = "auto"; agent: Optional[str] = None
    effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None
    mode: Literal["accept-edits", "auto", "plan"] = "accept-edits"
    dangerously_skip_permissions: bool = True; sandbox: bool = True; timeout_seconds: int = 1800

# DL/feature_launcher.py
def agy_is_snap(agy: Path) -> bool                                              # :333
def require_official_agy(agy: Path) -> None            # raises LaunchError(2, …) # :368
def agy_environment(base_env: Mapping[str, str] | None, *, unattended: bool) -> dict[str, str]  # :1069
def _require_agy_hooks(checkout: Path) -> None         # raises LaunchError(2, …) # :1125

# DL/sdd_coder/engine.py
class AttemptTelemetryCollector:                                                # :290
    def on_attempt_telemetry(self, telemetry: AttemptTelemetry) -> None         # :326
    def apply(self, action: Any, origin: Any = None) -> None                    # :337 (copies total_cost_usd at :346)
    def record(self) -> AttemptRecord                                           # :354
class SddCoderEngine:                                                           # :464
    async def _commit_declared_changes(self, task, expected, *, branch, path, feature) -> Optional[TaskResult]  # :3034
    def _usage_attribution_for(self, ctx, task, seat, *, attempt_uid, execution_id) -> UsageAttribution  # :3668 (dispatch_kind at :3674)
    # resolver wiring for any dispatcher exposing set_event_registry_resolver: :3941-3946

# DL/sdd_coder/models.py
class RosterSeat:  backend: Optional[DevAgentBackend] = None                    # :167
class AttemptRecord(BaseModel):  usage: Dict[str, Any]                          # :434, usage at :444

# GC/gemini4_agents.py
class Gemini4AgentsMixin:
    async def run_managed_agent(self, prompt: str, *, agent=ManagedAgent.ANTIGRAVITY, agent_config=None,
        model=None, environment="remote", environment_id=None, previous_interaction_id=None,
        system_instruction=None, files=None, media=None, tools=None, background=False,
        max_total_tokens=None, timeout=None, max_iterations=15, continuation_token=None,
        continuation_steps=None) -> AIMessage                                   # :177
    async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]             # :349
    async def upload_environment_file(self, environment_id, remote_path, file, *, mime_type=None, overwrite=True) -> Dict[str, Any]  # :367
    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes   # :397
    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]         # :404 (logs and returns on page cap, :423)
    async def delete_environment(self, environment_id: str) -> None                             # :426
# GC/gemini4_runtime.py: _lifecycle :898, _finish_call :924 (sets usage.estimated_cost :938, :947)
```

Constants: `DevAgentBackend` — `DL/models/base.py:429-431`; `JudgeBackend = Literal["claude-code", "codex", "mantle"]`
— `:985`; `_KEY_RULES` — `DL/sdd_coder/roster.py:20`; `_CLI_RULES` — `:24`; `EFFORT_FIELD_BY_BACKEND` —
`DL/sdd_coder/effort.py:13` (`apply_effort_to_profile` — `:118`); per-model thinking levels `GEMINI4_THINKING_LEVELS`
— checked in `build_generation_config`, `GC/gemini4_io.py:142-160`; `MAX_LINE_BYTES = 8192` — `DL/sdd_coder/telemetry.py:28`; `_MAX_FILE_PAGES = 1000` —
`GC/gemini4_agents.py:16`; `ManagedAgent.ANTIGRAVITY = "antigravity-preview-09-2026"` — `GC/models.py:127`;
pricing entries `gemini-4-neon` / `-hydrogen` / `-carbon` — `packages/ai-parrot/src/parrot/observability/cost/pricing/google.json:225,245,251`;
`UsageAttribution.dispatch_kind: Optional[str]` — `packages/ai-parrot/src/parrot/observability/attribution.py:23`;
pytest marker `live` — `packages/ai-parrot/pyproject.toml:1136`; Antigravity prompt asset —
`packages/ai-parrot/src/parrot/sdd/_assets/agents/agents/sdd-coder/agent.md` (YAML frontmatter present);
`agy --effort` accepts `low|medium|high|xhigh|max` (`agy --help`, 1.5.24).

### Integration Points

| New Component | Connects To | Via | Verified At |
|---|---|---|---|
| `GoogleAntigravityDispatcher` | `LLMCodeDispatcher.dispatch` | inheritance; overrides `_dispatch_loop` | `DL/dispatchers/llm.py:167,302` |
| `GoogleAntigravityDispatcher` | run registry | `_create_client` sets `client._events_registry` | `DL/dispatchers/llm.py:1083-1086` |
| `GoogleAntigravityDispatcher` | `GeminiClient` | `run_managed_agent`, environment helpers | `GC/gemini4_agents.py:177,349-430` |
| both dispatchers | `AttemptTelemetryCollector` | `session_host.on_attempt_telemetry()` | `DL/sdd_coder/engine.py:326` |
| `GoogleCodingDispatcher` | engine usage registry | `set_event_registry_resolver` (engine calls it when present) | `DL/sdd_coder/engine.py:3941` |
| `GoogleCodingDispatcher._preflight_agy` | `feature_launcher` | function calls, lazy import | `DL/feature_launcher.py:368,1125` |
| `RosterProbe._probe_one` | `agy_is_snap` | function call after the PATH lookup | `DL/sdd_coder/roster.py:99` |
| verification script | `parrot mcp-local sdd-coder` | `stdio_client` | `packages/ai-parrot/pyproject.toml:475` |

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.flows.dev_loop.dispatchers.GoogleAntigravityDispatcher`~~ / ~~`AntigravityAgentDispatcher`~~ — not yet
- ~~`parrot.flows.dev_loop.dispatchers.agy_usage.AgyUsageCodec`~~ — not yet
- ~~`parrot.flows.dev_loop.dispatchers.antigravity_remote`~~ — not yet
- ~~any `run_managed_agent` caller under `DL/`~~ — none today
- ~~`packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py`~~ — not yet
- ~~`cost_source` / `cost_coverage`~~ anywhere under `packages/ai-parrot/src` — not yet
- ~~`AttemptTelemetry.total_cost_usd`~~ — not yet (`DispatchCompleted.total_cost_usd` exists, `session_state.py:656`)
- ~~`PARROT_SDD_AGY_UNATTENDED` handling in `dispatchers/google_coding.py`~~ — only in `feature_launcher.py`
- ~~`AfterClientCallEvent` / `set_event_registry_resolver` in `dispatchers/google_coding.py`~~ — absent
- ~~`GoogleCodingDispatcher._emit_attempt_telemetry`~~ — the method exists only on `LLMCodeDispatcher`
- ~~`load_subagent_definition(name, host=…)`~~ — the function takes `name` only today
- ~~`list_environment_files(..., strict=…)`~~ — no such keyword today
- ~~`GeminiClient(event_registry=…)`~~ — no constructor argument; the registry is injected post-construction
- ~~a hash field in `list_environment_files` items~~ — (unverified — the probe records what the listing returns)
- ~~`EFFORT_FIELD_BY_BACKEND["google_antigravity"]`~~ — not yet
- ~~a `thinking_level` field on `ManagedAgentConfig`~~ — it has none (`GC/gemini4_io.py:108`); the level goes through the `GeminiClient` constructor (`GC/gemini4.py:95`)
- ~~a `stdio_client` caller under `packages/*/src` or `scripts/`~~ — none today

### Edit Sites (Blueprint Anchors)

Verified against: `1f699a1e76`

| File | Action | Verbatim anchor line | Verified at | Occurrences |
|---|---|---|---|---|
| `DL/models/telemetry.py` | MODIFY | `class AttemptTelemetry(BaseModel):` | `telemetry.py:43` | 1 |
| `DL/session_state.py` | MODIFY | `class SeatUsageSummary(_Frozen):` | `session_state.py:426` | 1 |
| `DL/sdd_coder/engine.py` | MODIFY | `    def record(self) -> AttemptRecord:` | `engine.py:354` | 1 |
| `DL/sdd_coder/engine.py` | MODIFY | `dispatch_kind = "sdk" if backend in ("claude", "claude-code")` | `engine.py:3674` | 1 |
| `DL/sdd_coder/telemetry.py` | MODIFY | `class AttemptUsageRow(BaseModel):` | `telemetry.py:43` | 1 |
| `DL/sdd_coder/telemetry.py` | MODIFY | `def build_attempt_row(` | `telemetry.py:163` | 1 |
| `DL/sdd_coder/summary.py` | MODIFY | `def _fold_attempt(acc: dict, attempt: AttemptRecord, task_id: str) -> None:` | `summary.py:139` | 1 |
| `DL/dispatchers/agy_usage.py` | CREATE | — | — | — |
| `DL/dispatchers/google_coding.py` | MODIFY | `    async def _create_process(` | `google_coding.py:629` | 1 |
| `DL/dispatchers/google_coding.py` | MODIFY | `    def _build_agy_prompt(` | `google_coding.py:548` | 1 |
| `DL/dispatchers/google_coding.py` | MODIFY | `    async def _stream_stdout_events(` | `google_coding.py:656` | 1 |
| `DL/dispatchers/google_coding.py` | MODIFY | `                        process = await self._create_process(` | `google_coding.py:415` | 1 |
| `DL/_subagent_defs.py` | MODIFY | `def load_subagent_definition(name: str) -> str:` | `_subagent_defs.py:91` | 1 |
| `DL/dispatchers/antigravity_remote.py` | CREATE | — | — | — |
| `DL/models/google_antigravity.py` | CREATE | — | — | — |
| `DL/dispatchers/google_antigravity.py` | CREATE | — | — | — |
| `GC/gemini4_agents.py` | MODIFY | `    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]:` | `gemini4_agents.py:404` | 1 |
| `DL/models/base.py` | MODIFY | `DevAgentBackend = Literal[` | `base.py:429` | 1 |
| `DL/models/__init__.py` | MODIFY | `from parrot.flows.dev_loop.models.google_coding import (` | `__init__.py:75` | 1 |
| `DL/dispatchers/__init__.py` | MODIFY | `from parrot.flows.dev_loop.dispatchers.google_coding import GoogleCodingDispatcher` | `__init__.py:26` | 1 |
| `DL/agent_builder.py` | MODIFY | `    if spec.agent == "google_coding":` | `agent_builder.py:268` | 1 |
| `DL/catalog.py` | MODIFY | `        id="google_coding",` | `catalog.py:280` | 1 |
| `DL/sdd_coder/roster.py` | MODIFY | `    "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),` | `roster.py:22` | 1 |
| `DL/sdd_coder/roster.py` | MODIFY | `            if self._which(binary) is None:` | `roster.py:99` | 1 |
| `DL/sdd_coder/effort.py` | MODIFY | `    "google_coding": "effort",` | `effort.py:17` | 1 |
| `examples/sdd-coder-mcp.yaml` | MODIFY | `google_coding (low\|medium\|high)` (substring of the comment line) | `sdd-coder-mcp.yaml:58` | 1 |
| `docs/sdd/AGY.md` | MODIFY | `### 4. Approval semantics` | `AGY.md:51` | 1 |
| `scripts/sdd/verify_antigravity_coder_live.py` | CREATE | — | — | — |
| `packages/ai-parrot/tests/flows/dev_loop/test_google_coding_dispatcher.py` | MODIFY | (unverified — check before use) existing dispatch tests need the `agy_checkout` fixture | — | — |

New test files (CREATE, test-only): `test_antigravity_live.py`, `test_antigravity_review_guards.py`,
`test_agy_usage_codec.py`, `test_antigravity_remote_manifest.py`, `test_google_antigravity_dispatcher.py`,
`test_verify_antigravity_script.py`, `sdd_coder/test_antigravity_telemetry.py`, `fixtures/agy_1_5_24_usage.jsonl`
— all under `packages/ai-parrot/tests/flows/dev_loop/`.

---

## 7. Implementation Notes & Constraints

### Patterns to Follow

- **Thin subclass over `LLMCodeDispatcher`** — the way `GoogleCompatCodeDispatcher` does it
  (`DL/dispatchers/google_compat.py:19-28`): pass a `client_factory`, keep provider imports inside it.
- **CLI usage codec** — `CodexUsageCodec` + `_emit_usage_event` (`DL/dispatchers/codex.py:786-827`): fail-open,
  one event per process, `usage_attribution(run_id, seat=node_id)`.
- **Terminal telemetry in `finally`** — as `LLMCodeDispatcher` does; never through a `dispatch.completed` payload
  (`DL/models/telemetry.py:1-8` explains why).
- **Live gate** — module-level `pytest.mark.skipif(os.environ.get(...) != "1")`, as
  `tests/flows/dev_loop/test_shell_prefix_live.py:16-18`. Do **not** copy `test_google_compat_live.py`, which reads
  `navconfig` at import time.
- `self.logger`, Pydantic v2, async I/O, `asyncio.to_thread` for hashing large files.

### Cost aggregation rules (M2, binding)

Per seat, over its attempts:
1. `cost_usd` = sum of the attempts whose cost is known; `null` when none is known.
2. `cost_source`: the single source shared by all attempts with a known cost; `"mixed"` when they differ; when no
   cost is known, the shared source of the attempts (`"quota/unavailable"` stays visible), else `"unavailable"`.
3. `cost_coverage`: `"partial"` when at least one attempt has a known cost and at least one does not, or when the
   known attempts differ in coverage; otherwise the shared coverage; `"unknown"` when no cost is known.
4. Retries and failed attempts are attempts: the same rules apply.
5. `usage_known` keeps its meaning (token availability) and is independent of cost availability.
6. `"total_reported"` is used only where the provider documents that scope. Token-priced estimates are
   `"model_tokens_only"`: Google bills Antigravity for model tokens **and** tool usage, so `google.json` rates
   alone are a qualified estimate.

### Known Risks / Gotchas

- **Preview API may reject local function tools or `environment=None`.** C1 probe records it; `remote_sync` is the
  working bridge and M7 is not built.
- **Remote listing semantics are unknown until the probe.** If the listing cannot be scoped to the project root,
  cannot be shown complete, or carries no hashes and downloads exceed the limits, `remote_sync` fails closed and
  the seat is unusable — escalate rather than weaken AC-12.
- **Remote sandbox has no project `.venv`.** The agent cannot run the task's `pytest` remotely; the engine's
  task-tier validation after sync is the gate, and repair happens through normal retry attempts.
- **Leaked sandboxes.** `delete_environment` in a shielded `finally` with a bounded timeout.
- **Existing `google_coding` tests break** once the preflight runs: their temp `cwd` has no hook. They adopt the
  `agy_checkout` fixture; they must not bypass the preflight.
- **`agy_environment` also forces the Bubblewrap backend and strips Claude-native sandbox markers.** That is the
  intended unattended environment (`docs/sdd/AGY.md` §4); confirm in the M4 test that `PARROT_EXPERIENCE_SESSION`
  still reaches the child.
- **Hook provisioning in disposable repos.** `import parrot` changes the working directory (navconfig), so
  `parrot sdd install` must be given `--path <repo>` explicitly, and `--portable` avoids baking host paths.
- **Sandboxed coder seats have no credentials.** M0 and M9 are written by a coder but executed by the operator on
  the host; the verdict file and the captured fixture are committed on the feature branch by the operator.
- **`agy` model ids** for `catalog.py` and the examples come from `agy models` on the host at M8 time. Ids quoted
  in the brainstorm (`gemini-4-carbon-medium`, `gemini-4-neon-medium`, `gemini-4-neon-high`) are
  (unverified — check before use).
- **Whether the managed agent honours `thinking_level` is unverified.** The level is passed through the client
  constructor; M0 records in the verdict (`thinking_level_honoured`) whether a run with a level set is accepted.
  If the API rejects it, the mapping stays and the seat reports the rejection as a dispatch error — the level is
  never dropped silently.
- **Strong-model listing precedes pass-rate data** (owner decision). The `agy` id `gemini-4-neon-high` is
  (unverified — check before use); confirm with `agy models` before writing the example.
- **Model families differ.** `google_antigravity` validates `Gemini4Model` ids; `google_coding` accepts `agy`
  ids. Each dispatcher validates its own family and reports an invalid id at probe/start, not mid-wave.
- **Shared files.** `engine.py` is also touched by other active `sdd_coder` work; keep the two edits local to the
  anchors in §6.
- **Open ledger issue `ca0feeedadd9`** (agy init event nests `cwd` under `event['init']`) is adjacent to the codec:
  read model/session fields from both shapes.

### External Dependencies

| Package | Version | Reason |
|---|---|---|
| `google-genai` | `>=3.6.1` (already in `ai-parrot-client-google`) | Interactions + environments API; lazy import only |
| `mcp` | `>=1.28.1,<2` (`packages/ai-parrot/pyproject.toml:475`) | stdio client in the verification script |
| `agy` CLI | official `1.5.24` | `google_coding` runtime; snap refused |

No new package.

### Known Shortcuts

| Module | Shortcut | Limit | Upgrade when |
|---|---|---|---|
| M5 | declared deletions are rejected | a task that deletes a file cannot run on the `remote_sync` seat | a real task needs it |
| M6 | cost is a token-price estimate | excludes tool usage fees | the provider reports a total, or tool usage is metered |
| M3 | tolerant key search instead of a pinned event schema | a renamed usage key yields `null`, not an error | `agy` documents the stream schema |

---

## Consequences

<!-- decision-audit: input_digest=sha256:74319290507a3bcf4755cdff8f08a4ccf153314d624f3f5488bb370c70b0b667 evaluation_digest=sha256:928a7c025fd8ecdeaed97b8b0463f742e377e350ffd05f3ab50b30d4868e3766 rules_version=1 status=pass -->

Audit status: `pass` (exit 0)

Findings:
- none

Diagnostics:
- `SPEC_BLOCK_MISSING`; path: /home/jesuslara/proyectos/ai-parrot/sdd/specs/antigravity-agent-sdd-coder.spec.md; message: no fenced yaml block under '## Decisions'

Coverage:
- Subsystems: bots, clients, config, dev-loop, flows, knowledge-graphindex, knowledge-pageindex, knowledge-wiki, memory, sdd-tooling, skills, tools
- Unmapped tags: antigravity, gemini4, live-testing, sdd-coder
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
      "sdd-tooling",
      "skills",
      "tools"
    ],
    "targets_resolved": 0,
    "targets_total": 0,
    "unmapped_tags": [
      "antigravity",
      "gemini4",
      "live-testing",
      "sdd-coder"
    ]
  },
  "diagnostics": [
    {
      "code": "SPEC_BLOCK_MISSING",
      "decision_id": null,
      "message": "no fenced yaml block under '## Decisions'",
      "path": "/home/jesuslara/proyectos/ai-parrot/sdd/specs/antigravity-agent-sdd-coder.spec.md"
    }
  ],
  "evaluation_digest": "sha256:928a7c025fd8ecdeaed97b8b0463f742e377e350ffd05f3ab50b30d4868e3766",
  "exit_code": 0,
  "findings": [],
  "input_digest": "sha256:74319290507a3bcf4755cdff8f08a4ccf153314d624f3f5488bb370c70b0b667",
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

- [ ] **Q1 — C1 vs C2 for `antigravity-preview-09-2026`**: does the live API let the managed agent call client-side
  function tools, or does it run only in the remote sandbox? Left to Phase 0 by the owner (2026-12-04); answered by M0. Spec position: `remote_sync` is always
  built; `local_tools` only on a `supported` verdict. — *Owner: Engineering (Phase 0)*
- [ ] **Q2 — `agy 1.5.24` stream usage/cost fields**: does the terminal `result` event carry tokens or cost?
  Left to Phase 0 by the owner (2026-12-04); answered by M0's captured fixture. Spec position: tolerant codec, `null` + `quota/unavailable` when absent. —
  *Owner: Engineering (Phase 0)*
- [x] **Q3 — Strong-model eligibility** — *Resolved by Jesus Lara, 2026-12-04*: both seats are listed in
  `complexity.strong_models` (`google_antigravity` / `gemini-4-neon`, `google_coding` / `gemini-4-neon-high`).
- [x] **Q4 — Default live models** — *Resolved by Jesus Lara, 2026-12-04*:
  `PARROT_LIVE_ANTIGRAVITY_API_MODEL=gemini-4-neon`, `PARROT_LIVE_AGY_MODEL=gemini-4-neon-medium`.
- [x] **Q5 — Effort mapping for `google_antigravity`** — *Resolved by Jesus Lara, 2026-12-04*: build it now
  (`EFFORT_FIELD_BY_BACKEND` → `thinking_level`, M6 + M8, AC-18).
- [x] **Q6 — `dispatch_kind` for `google_antigravity`** — *Resolved by Jesus Lara, 2026-12-04*: `"sdk"`.
- [x] **Q7 — Who runs the live steps** — *Resolved by Jesus Lara, 2026-12-04*: the operator, on the host; the
  worker waits at M6 until the verdict file is committed on the feature branch.

---

## Worktree Strategy

- **Isolation**: one feature worktree for FEAT-966; `sdd-coder` gives each task its own sub-worktree.
- **Module dependency graph**:
  - M2 → M1 (reads the new `AttemptTelemetry` fields)
  - M4 → M1 (builds `AttemptTelemetry` with cost fields), M4 → M3 (imports `AgyUsageCodec`)
  - M6 → M0 (probe verdict), M6 → M1, M6 → M5 (imports the manifest functions)
  - M7 → M6 (same class), M7 → M0 (verdict)
  - M8 → M4, M8 → M6 (imports both dispatchers and the new profile)
  - M9 → M0 (same file), M9 → M2, M9 → M8
  - M10 → M2 (`measurement_projection`), M10 → M8
  - No edge: M0, M1, M3, M5 run concurrently; M2 and M4 run concurrently after M1 (M4 also after M3).
- **Shared files**: `dispatchers/google_antigravity.py` (M6, M7); `test_antigravity_live.py` (M0, M9).
- **Exclusive resources**: the live runs of M0 and M9 (operator, host credentials, provider quota, remote
  sandboxes) — `parallel: false`.
- **Cross-feature dependencies**: none must merge first. Watch concurrent edits to `sdd_coder/engine.py`,
  `sdd_coder/roster.py`, `agent_builder.py` and `models/base.py` from other active dev-loop features (FEAT-964
  `amazon-ergo-code-seat` adds a backend at the same sites).

---

## 9. Design Research Cross-Check

> Model: `gpt-5.6-luna` · Status: skipped (brainstorm status is `exploration`, not `accepted`)

| # | Suggestion (kind) | Disposition | Reason | Landed in |
|---|---|---|---|---|

Summary: **0** confirmed · **0** rejected · **0** escalated.

Expert consult (`parrot sdd experts consult`): no expert scope matches this document.

---

## 10. Documentation

- **Policy**: `required`
- **Pages**:
  - `wiki/sdd-tooling/dev_loop/antigravity-coder-seats.md` — create: the two seats, roster examples, hook
    preflight, bridge modes, cost provenance/coverage vocabulary, how to run the live suite and the script.
  - `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md` — update: backend list and the cost columns of the seat
    summary.
- **API modules**:
  - `parrot.flows.dev_loop.dispatchers.google_antigravity`
  - `parrot.flows.dev_loop.dispatchers.antigravity_remote`
  - `parrot.flows.dev_loop.dispatchers.agy_usage`

---

## Revision History

| Version | Date | Author | Change |
|---|---|---|---|
| 0.1 | 2026-12-04 | Jesus Lara | Initial draft from the brainstorm (Option A) |
| 0.2 | 2026-12-04 | Jesus Lara | Q3–Q7 resolved: both seats strong-model eligible, neon live defaults, effort mapping built, `dispatch_kind="sdk"`, operator runs live steps |
