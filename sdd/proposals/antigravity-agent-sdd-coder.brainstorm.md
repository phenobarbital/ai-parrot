---
# SDD flow type and base branch (FEAT-145).
# - type: feature  (default)  → base_branch: the base_branch in sdd/config.json (or any non-hotfix branch)
# - type: hotfix              → base_branch MUST be the hotfix_base in sdd/config.json
type: feature
base_branch: dev
# projects: parts of the codebase this doc concerns. Use the project areas of your
#   repository (`sdd/CONVENTIONS.md` § Project areas, or the `projects` list in
#   `sdd/config.json`). Unknown values warn, not fail.
projects: [ai-parrot, ai-parrot-client-google, dev-loop, sdd-tooling]
# tags: free-form kebab-case keywords for organizing specs (e.g. memory, mcp).
tags: [antigravity, sdd-coder, gemini4, dev-loop, live-testing]
---

# Brainstorm: Antigravity Agent as an sdd-coder Seat & Live E2E Verification

**Date**: 2026-12-04
**Author**: Jesus Lara
**Status**: exploration
**Recommended Option**: Option A

---

## Problem Statement

`sdd-coder` (`parrot mcp-local sdd-coder`) orchestrates parallel, task-scoped coding attempts on isolated git sub-worktrees for `sdd-worker`, currently proven in production with Claude Code (`native`/`claude-code`), Codex (`codex`), Amazon Bedrock Mantle (`nova`), and Gemini OpenAI-compat (`google-compat`) seats.

Google now offers **two distinct Antigravity coding-agent surfaces** alongside native `agy` sub-agents:

1. **Google Gemini Managed Agent API (`antigravity-preview-09-2026`)**: exposed via `google-genai==3.6.1`'s Interactions API (`client.interactions.create(agent="antigravity-preview-09-2026", environment="remote", ...)`) and already partially wrapped in `packages/ai-parrot-client-google` (`GeminiClient.run_managed_agent`, `ManagedAgent.ANTIGRAVITY`, `EnvironmentConfig`, and `create_environment`/`upload_environment_file`/`download_environment_file`/`delete_environment`), but **not yet wired** into `dev_loop` dispatchers or `sdd-coder`.
2. **Local Antigravity CLI (`agy 1.5.24`)**: partially wired as `backend: google_coding` (`GoogleCodingDispatcher`, `roster.py`, `effort.py`, `agent_builder.py`), but never validated end-to-end as an `sdd-coder` seat and missing critical production invariants (`dispatch_kind` misclassified as `"in-process"`, no token/cost usage emission, no `PARROT_SDD_AGY_UNATTENDED=1` enforcement, no community snap refusal, stale model catalog, and Claude-oriented subagent prompt text).

Today we have **no empirical live evidence** proving whether `antigravity-preview-09-2026` (API), `google_coding` (local `agy` CLI), or native `agy` `invoke_subagent` can reliably execute a real `sdd-coder` coding task (write code + tests, pass scoped `pytest`, emit valid `DevelopmentOutput`, pass file-fidelity & banned-import gates, merge cleanly, and report wall-clock + cost measurements) when invoked by `sdd-worker` from **any host** (Claude Code, Codex, or `agy`).

## Constraints & Requirements

- **Host-agnostic `sdd-worker` compatibility**: The Antigravity coding seat(s) MUST be callable via `parrot-sdd-coder` MCP regardless of which host runs `sdd-worker` (Claude Code, Codex, or `agy`), not only when hosted inside `agy`.
- **Empirical path probing**: Must probe both the Gemini API Managed Agent (`antigravity-preview-09-2026` via `GeminiClient.run_managed_agent`) — explicitly preferred by the operator for `parrot-sdd-coder` MCP — and the local `agy` CLI (`google_coding`), plus optional native `agy` sub-agent parity, so architectural choices are grounded in live runtime behavior.
- **Multi-backend roster coexistence**: Where both Antigravity mechanisms prove viable, `sdd-coder` MUST allow configuring multiple Antigravity backends simultaneously in `kwargs.roster` (distinct `(backend, model)` seats runnable in parallel waves).
- **Real coding + test execution**: Live verification MUST execute a real code + pytest implementation task (not a mocked reply), validating `DevelopmentOutput` JSON, file fidelity, banned-import lint (`TID251`), scoped `pytest`, and clean git merge onto the feature branch.
- **Wall-clock and cost measurement (measurement-only, no budget blocking)**: Every live test and telemetry row MUST record `{wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source}` without aborting runs on a cost cap. When a backend (such as quota-billed `agy` CLI) omits USD cost or token counts, record `null` with an explicit `cost_source` (e.g., `"quota/unavailable"`) rather than fabricating zeros.
- **Strict isolation & opt-in live execution**:
  - Pytest live E2E tests MUST run in a self-contained temporary git repository/worktree under `tmp_path`, marked `@pytest.mark.live` (excluded from default CI/unit runs, skipped cleanly when credentials or `agy` binary are absent).
  - Full live `sdd-worker` orchestration smoke verification MUST be delivered as a runnable script under `scripts/`.
- **Coding seat only (reviewer ban preserved)**: Antigravity (`agy` and `antigravity-preview-09-2026`) remains strictly barred from all reviewer/judge roles (`JudgeBackend`, `CLAUDE.md` / `models/base.py:972`).
- **Lazy provider imports (FEAT-523)**: `packages/ai-parrot` MUST NOT add a top-level dependency or top-level import on `google-genai` or `parrot.clients.google`; provider imports stay lazy inside factory/dispatcher methods.
- **Shared environment protection**: Unattended `agy` dispatches MUST set `PARROT_SDD_AGY_UNATTENDED=1`, refuse the community snap build (`docs/sdd/AGY.md` §4–§5), and never mutate the main checkout's `.venv`.

---

## Options Explored

### Option A: Dual-Backend Antigravity Architecture (`google_antigravity` API Seat + Hardened `google_coding` CLI Seat) with Diagnostic Probe & Two-Tier Live E2E Harness

Build a **live capability probe first** to determine how `antigravity-preview-09-2026` behaves on local coding tasks, then support **both** Antigravity MCP backends simultaneously in `sdd-coder` alongside full live E2E verification:

1. **Diagnostic Live Probe (`pytest -m live`)**: Probes `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` in two execution modes:
   - **Mode C1 (Foreground Local-Tool Bridge)**: Passes cwd-confined local function tools (`read_file`, `write_file`, `edit_file`, `run_command`, `run_validation`) to `run_managed_agent(..., environment=None | "remote", tools=...)` so the managed agent operates directly inside the local git sub-worktree via `Gemini4RuntimeMixin._run_rounds()`.
   - **Mode C2 (Remote Sandbox Sync Bridge)**: Provisions a remote sandbox (`create_environment`), uploads task + contract/target files (`upload_environment_file`), executes `antigravity-preview-09-2026` in `environment="remote"` / `environment_id`, downloads modified/created declared files (`list_environment_files` / `download_environment_file`) back into the local git sub-worktree, and cleans up (`delete_environment`).
2. **New `google_antigravity` Backend**: Adds `GoogleAntigravityDispatchProfile` + `GoogleAntigravityDispatcher` using the mode proven by the probe (preferring C1 local tools if supported, falling back to C2 remote-sandbox file sync + local `SddCoderEngine` validation). Registers `"google_antigravity"` in `DevAgentBackend`, `agent_builder.py`, `roster.py` (`_KEY_RULES` for `GEMINI_API_KEY`/`GOOGLE_API_KEY`), `effort.py`, and `catalog.py`. Emits exact `AfterClientCallEvent` usage + `CostCalculator` USD cost (using existing `google.json` `gemini-4-*` pricing) and `AttemptTelemetry`.
3. **Hardened `google_coding` Backend (Local `agy` CLI)**: Fixes all 6 verified gaps in `GoogleCodingDispatcher` and `sdd_coder`:
   - Classifies `google_coding` (and `gemini`) as `dispatch_kind = "cli"` in `SddCoderEngine._usage_attribution_for`.
   - Adds `AgyUsageCodec` + `AfterClientCallEvent` + `AttemptTelemetry` emission (extracting tokens/cost when emitted by `agy 1.5.24` `stream-json`, or recording `cost_usd=None, cost_source="quota/unavailable"`).
   - Injects `PARROT_SDD_AGY_UNATTENDED=1` in `_create_process`, enforces official-binary snap refusal in both `GoogleCodingDispatcher` and `RosterProbe`.
   - Aligns `sdd-coder` prompt loading with `agy` tool names (`run_command`, `view_file`, `write_file`, `edit_file`) and refreshes `catalog.py` / `examples/sdd-coder-mcp.yaml`.
4. **Two-Tier Live Verification**:
   - **Tier 1 (`pytest -m live`)**: Runs full `SddCoderToolkit`/`SddCoderEngine` lifecycle (`coder_begin_execution` → `coder_plan` → `coder_run_chunk` → `coder_wait` → fidelity + lint + `coder_merge` → `coder_cleanup` → `coder_end_execution`) in an isolated `tmp_path` git repo for each enabled Antigravity backend (`google_antigravity`, `google_coding`), reporting wall-clock and cost metrics.
   - **Tier 2 (Runnable Verification Script)**: `scripts/sdd/verify_antigravity_coder_live.py` launches a real `parrot mcp-local sdd-coder` server with a temporary roster config, drives a host-agnostic `sdd-worker` end-to-end (plus optional `--mode native-agy` probe), and outputs a structured JSON + Markdown wall-clock & cost comparison report.

✅ **Pros:**
- Directly fulfills the operator's preference for `antigravity-preview-09-2026` API (`google_antigravity`) while ensuring zero dead-ends if the preview API restricts local function tools or local `.venv` execution.
- Supports **multiple Antigravity backends simultaneously** in `sdd-coder`'s roster (e.g., `google_antigravity` + `google_coding` in parallel waves).
- Host-agnostic via `parrot-sdd-coder` MCP (callable by `sdd-worker` on Claude Code, Codex, or `agy`).
- Closes all 6 verified `google_coding` production gaps (telemetry, unattended safety, snap refusal, `dispatch_kind`, prompt/model alignment).
- Reuses `GeminiClient` (`ai-parrot-client-google`), `CostCalculator` (`google.json`), `SpecUsageRecorder`, and `LLMCodeDispatcher` tool safety primitives.

❌ **Cons:**
- Largest scope across both `ai-parrot` and `ai-parrot-client-google` touchpoints (new dispatcher + CLI dispatcher hardening + two-tier harness).
- Exact transport strategy inside `GoogleAntigravityDispatcher` (C1 local-tool loop vs C2 remote-sandbox file sync) hinges on the live probe result for `antigravity-preview-09-2026`.
- Maintaining two Antigravity dispatchers adds modest long-term surface area compared to a single backend.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-genai` | Interactions API & `antigravity-preview-09-2026` Managed Agent | `==3.6.1` (root `pyproject.toml:25`, `>=3.6.1` in `ai-parrot-client-google`) |
| `pydantic` | Dispatch profiles, `DevelopmentOutput`, telemetry/report models | `>=2.12.5,<3` (`packages/ai-parrot/pyproject.toml:54`) |
| `navconfig` | Reading `GEMINI_API_KEY` / `GOOGLE_API_KEY` from `env/.env` | `>=2.5.2` (`packages/ai-parrot/pyproject.toml:108`) |
| `pytest` + `pytest-asyncio` | Opt-in `@pytest.mark.live` probe and E2E test suite | `pytest>=8.0`, `pytest-asyncio==1.5.0` (`pyproject.toml:64-65`) |
| `agy` CLI | Local Antigravity headless coding runtime (`google_coding`) | Official binary `~/.local/bin/agy` (`1.5.24` verified locally; snap refused) |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` — `GeminiClient`
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` — `run_managed_agent`, `create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`
- `packages/ai-parrot-client-google/src/parrot/clients/google/models.py` — `ManagedAgent.ANTIGRAVITY`, `Gemini4Model`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` — `GoogleCodingDispatcher`
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py` — cwd-confined tool schemas, `ValidationCapability`, `worktree_environment` guards
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex_usage.py` — pattern for CLI usage codec (`CodexUsageCodec`)
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` — `SddCoderEngine`, `AttemptTelemetryCollector`, `_usage_attribution_for`, `_commit_declared_changes`
- `packages/ai-parrot/src/parrot/observability/cost/pricing/google.json` — existing `gemini-4-neon`, `gemini-4-carbon`, `gemini-4-hydrogen` pricing tables

---

### Option B: Hardened Local `agy` CLI Seat Only (`google_coding`) + Diagnostic-Only API Probe

Focus production seat implementation strictly on hardening `GoogleCodingDispatcher` (`backend: google_coding` invoking local `agy` CLI) so `sdd-coder` has one battle-tested Antigravity MCP seat, while shipping a lightweight, standalone live probe test for `antigravity-preview-09-2026` (`GeminiClient.run_managed_agent`) and native `agy` `invoke_subagent` purely to gather feasibility and cost data for a future follow-up spec.

✅ **Pros:**
- Fastest, lowest-risk path to a reliable host-agnostic Antigravity seat in `sdd-coder`.
- Local `agy` CLI executes directly inside the git sub-worktree with full access to monorepo packages, local `.venv`, `pytest`, and Bubblewrap sandboxing — no remote sandbox sync limitations.
- Avoids coupling `sdd-coder` production code to an experimental `-preview-09-2026` Interactions endpoint until live data proves it beats or complements `agy`.

❌ **Cons:**
- Does **not** ship a usable `antigravity-preview-09-2026` API seat in `sdd-coder` (operator explicitly preferred Path C and multi-backend coexistence).
- Every Antigravity seat requires a locally installed, authenticated official `agy` binary and shares local account quota.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `agy` CLI | Primary coding seat subprocess (`--print --output-format stream-json`) | Official `~/.local/bin/agy` `1.5.24` |
| `google-genai` | Diagnostic-only live probe for `antigravity-preview-09-2026` | `==3.6.1` (already installed) |
| `pytest` + `pytest-asyncio` | Live E2E test suite | `pytest>=8.0`, `pytest-asyncio==1.5.0` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` — `GoogleCodingDispatcher`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` — `SddCoderEngine`
- `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` — snap-refusal check (`OFFICIAL_AGY_INSTALL`)
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` — diagnostic probe target only

---

### Option C: Pure `antigravity-preview-09-2026` API Seat (`google_antigravity`) via Remote Sandbox Sync Only

Implement only a cloud/API-backed `GoogleAntigravityDispatcher` over `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` using `EnvironmentConfig` remote sandboxes (`create_environment` / `upload_environment_file` / `download_environment_file` / `delete_environment`), with no changes to `GoogleCodingDispatcher` or local `agy` CLI support.

✅ **Pros:**
- Zero local CLI installation, authentication, or snap-confinement dependencies — works anywhere `GEMINI_API_KEY` is configured (including containers and CI).
- Guaranteed structured token usage from the Interactions API and deterministic USD cost via `CostCalculator` + `google.json`.
- Cleanest isolation boundary: the agent cannot touch host files or `.venv` because it runs in Google's remote sandbox.

❌ **Cons:**
- Remote sandbox lacks the local repo's `.venv`, full uv workspace editable installs, and sibling packages; unless local function tools (Mode C1) work, the agent cannot run local `pytest` during implementation and must rely purely on post-download validation & repair attempts.
- Uploading/downloading context files scales poorly for tasks touching large modules or complex import graphs.
- Leaves all 6 verified gaps in `GoogleCodingDispatcher` unfixed and prevents running local `agy` and API Antigravity seats side-by-side.

📊 **Effort:** Medium

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `google-genai` | `interactions.create` + `environments` APIs via `GeminiClient` | `==3.6.1` |
| `pydantic` | Profile & `DevelopmentOutput` validation | `>=2.12.5,<3` |
| `pytest` + `pytest-asyncio` | Opt-in live E2E test suite | `pytest>=8.0`, `pytest-asyncio==1.5.0` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py` — `GeminiClient`
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` — `Gemini4AgentsMixin`
- `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py` — `ManagedAgentConfig`, `EnvironmentConfig`, `EnvironmentSource`
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` — `_commit_declared_changes`, fidelity & lint gates

---

### Option D (Unconventional): Persistent `agy acp` (Agent Client Protocol) Subprocess Bridge + API Fallback

Instead of cold-spawning `agy --print --output-format stream-json` per attempt, wrap `agy acp` (the Agent Client Protocol JSON-RPC stdio server newly available in `agy 1.5.24`) as a persistent session adapter inside `sdd-coder`, paired with a `GeminiClient` API fallback when `agy` is unavailable.

✅ **Pros:**
- Structured JSON-RPC turn/tool/cancellation semantics instead of scraping volatile `stream-json` text schemas across `agy` auto-updates.
- Eliminates per-attempt CLI cold-start overhead and aligns naturally with `sdd-coder`'s concurrent asyncio stdio architecture.

❌ **Cons:**
- `agy acp`'s wire protocol is completely undocumented and unverified in this codebase (zero existing client code, mocks, or fixtures).
- Still requires a local `agy` binary and adds a brand-new protocol client layer to maintain.
- Does not directly validate or prioritize the `antigravity-preview-09-2026` Gemini Interactions API the operator prefers.

📊 **Effort:** High

📦 **Libraries / Tools:**
| Package | Purpose | Notes |
|---|---|---|
| `agy` CLI (`agy acp`) | Persistent JSON-RPC Agent Client Protocol stdio runtime | `1.5.24` (unverified protocol stability) |
| `google-genai` | Fallback `antigravity-preview-09-2026` API | `==3.6.1` |
| `pytest` + `pytest-asyncio` | Live E2E test suite | `pytest>=8.0`, `pytest-asyncio==1.5.0` |

🔗 **Existing Code to Reuse:**
- `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` — `SddCoderEngine`
- `packages/ai-parrot/src/parrot/flows/dev_loop/procs.py` — bounded subprocess management (`run_bounded`)

---

## Recommendation

**Option A** is recommended because:

- **Matches operator priorities directly**: It puts the preferred `antigravity-preview-09-2026` Gemini API seat (`google_antigravity`) front and center while explicitly probing whether local function tools (Mode C1) or remote sandbox file sync (Mode C2) works live before locking in the dispatcher's execution bridge.
- **Zero single-point-of-failure**: Hardening the already-scaffolded `google_coding` (`agy` CLI) seat in the same effort guarantees a working, host-agnostic Antigravity seat even if `antigravity-preview-09-2026` has preview-era limitations (rate limits, sandbox isolation, or local-tool restrictions).
- **Enables simultaneous multi-backend rosters**: Operators can configure both `google_antigravity` (API-billed, exact token/USD telemetry, zero CLI install) and `google_coding` (local `agy` CLI, full local `.venv` & `pytest` access) in `kwargs.roster` at the same time — giving `sdd-coder` distinct Antigravity seats per parallel wave.
- **Acceptable tradeoff**: We accept **High** (vs Medium) effort and maintaining two thin dispatchers (~250–350 LOC each) in exchange for empirical certainty, full host-agnostic coverage, and eliminating 6 concrete bugs already sitting in `GoogleCodingDispatcher` / `sdd_coder`.

---

## Feature Description

### User-Facing Behavior

1. **Roster configuration (`examples/sdd-coder-mcp.yaml` / `.parrot/mcp-toolkits.yaml`)**:
   - Operators can configure one or both Antigravity seats in `sdd-coder`'s `kwargs.roster`:
     - `backend: google_antigravity` (model: e.g. `gemini-4-carbon` or `gemini-4-neon`, backed by `ManagedAgent.ANTIGRAVITY` / `antigravity-preview-09-2026` via `GEMINI_API_KEY` or `GOOGLE_API_KEY` in `env/.env`).
     - `backend: google_coding` (model: e.g. `auto`, `gemini-4-carbon-medium`, or `gemini-4-neon-medium`, backed by official local `agy` CLI).
   - Both seats are probed automatically on the first `coder_plan` call, report clear unavailability reasons if credentials/CLI/snap checks fail, and appear in `coder_status`/`coder_wait` per-seat summaries (`SeatUsageSummary`) with wall-clock duration, token totals, and USD cost (or `null` when unavailable).
2. **Host-agnostic `sdd-worker` execution**:
   - Whether `sdd-worker` runs under Claude Code, Codex, or Google Antigravity (`agy`), it calls the standard `parrot-sdd-coder` MCP tools (`coder_begin_execution` → `coder_plan` → `coder_run_chunk` → `coder_wait` → `coder_merge` → `coder_cleanup` → `coder_end_execution`) without host-specific branching.
3. **Opt-in live E2E pytest suite (`pytest -m live`)**:
   - Runs diagnostic capability probes (`antigravity-preview-09-2026` Mode C1 vs C2, and local `agy`) plus full `SddCoderEngine`/`SddCoderToolkit` end-to-end coding tests in an isolated `tmp_path` git repository.
   - Configurable via environment variables (`PARROT_LIVE_AGY_MODEL`, `PARROT_LIVE_ANTIGRAVITY_API_MODEL`). Skips cleanly when `GEMINI_API_KEY`/`GOOGLE_API_KEY` or official `agy` is missing.
4. **Runnable `sdd-worker` verification script (`scripts/sdd/verify_antigravity_coder_live.py`)**:
   - Provisions a disposable temp git repo with a realistic mini-feature (1–2 Python tasks requiring real code + pytest tests), launches a real `parrot mcp-local sdd-coder` server, drives an end-to-end `sdd-worker` run against configured Antigravity seat(s) (with `--backend google_antigravity|google_coding|both` and optional `--native-agy`), and prints + saves a JSON/Markdown measurement report (`wall_clock_s`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `outcome`, `tests_passed`).

### Internal Behavior

1. **Live Capability Probe (Phase 0 / Spike Gate)**:
   - Exercises `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` against the live `v1beta` Interactions API:
     - **Probe C1**: Registers a minimal local read/write function tool with `environment=None` and with `environment="remote"` to verify whether `antigravity-preview-09-2026` invokes client-side local tools via `_run_rounds()`.
     - **Probe C2**: Provisions a remote environment (`create_environment`), uploads a Python stub + test file (`upload_environment_file`), asks `antigravity-preview-09-2026` to edit/create the target files and return structured `DevelopmentOutput` JSON, then lists and downloads modified files (`list_environment_files`, `download_environment_file`) and deletes the environment (`delete_environment`).
     - **Probe A**: Runs `agy --print ... --output-format stream-json --json-schema ... --sandbox --dangerously-skip-permissions` under `PARROT_SDD_AGY_UNATTENDED=1` in a temp worktree to verify stream event schema, usage/cost fields in `agy 1.5.24`, and tool execution under `parrot-sdd-permissions`.
2. **`GoogleAntigravityDispatcher` (`backend: google_antigravity`)**:
   - Lazily imports `GeminiClient`, `ManagedAgent`, `ManagedAgentConfig`, `EnvironmentConfig`, `EnvironmentSource` from `parrot.clients.google` (preserving FEAT-523 isolation).
   - Enforces `WORKTREE_BASE_PATH` containment on `cwd`.
   - Builds the `sdd-coder` prompt (`load_subagent_definition("sdd-coder")` + `load_project_conventions(cwd)` + `TaskScopedBrief` + `DevelopmentOutput` JSON schema).
   - Executes using the probe-validated bridge:
     - If **C1 (local tools)** works: binds cwd-confined read/write/edit/run_command/run_validation tools (reusing `worktree_environment` & `test_scope.guard` protections) and runs `GeminiClient.run_managed_agent(...)` in foreground mode.
     - If **C2 (remote sandbox sync)** is required: snapshots declared MODIFY + referenced contract files (within size/count guardrails) into a remote sandbox via `create_environment` + `upload_environment_file`, invokes `run_managed_agent(..., environment_id=env_id)`, downloads **only** declared CREATE/MODIFY paths back into `cwd` (rejecting path traversal and `sdd/tasks/` / `sdd/ledger/`), always deletes the remote environment in `finally`, and runs local task-tier validation if configured.
   - Emits `AfterClientCallEvent` (carrying `CompletionUsage` + `CostCalculator`-resolved USD cost via `SpecUsageRecorder` / `UsageRecordingSubscriber`) and `AttemptTelemetry` (wall-clock `duration_s`, `turns`, `resolved_model`, `provider_input_tokens`, `provider_output_tokens`, `cost_usd`, `cost_source="pricing_table"` or `"provider"`).
   - Parses and validates `DevelopmentOutput` from the final response text.
3. **`GoogleCodingDispatcher` & `sdd_coder` Hardening (`backend: google_coding`)**:
   - Updates `SddCoderEngine._usage_attribution_for` (`engine.py:3674`) so `google_coding` (and `gemini`) emit `dispatch_kind="cli"`.
   - Adds `AgyUsageCodec` (mirroring `CodexUsageCodec`) to parse token/usage/cost/model/turn metadata from `agy 1.5.24` `stream-json` events, emit `AfterClientCallEvent` via `set_event_registry_resolver`, populate `DispatchCompleted` usage fields for `AttemptTelemetryCollector`, and tag `cost_source` as `"provider"` / `"pricing_table"` / `"quota/unavailable"`.
   - Injects `PARROT_SDD_AGY_UNATTENDED=1` in `GoogleCodingDispatcher._create_process` and adds snap-binary refusal in both `GoogleCodingDispatcher` and `RosterProbe._probe_one` (reusing `feature_launcher`'s snap check).
   - Ensures `GoogleCodingDispatcher._build_agy_prompt` supplies Antigravity-native tool instructions (from `.agents/agents/sdd-coder/agent.md` or packaged `sdd/_assets/agents/agents/sdd-coder/agent.md`) when `profile.subagent == "sdd-coder"`, rather than Claude's `Bash`/`Read`/`Write` wording.
   - Updates `SddCoderEngine._commit_declared_changes` compatibility so uncommitted edits from either `google_antigravity` or `google_coding` (when `.git` is read-only under sandbox) are cleanly extracted, linted (`TID251`), fidelity-checked, and committed on the attempt branch.
4. **Measurement Schema (Non-Blocking)**:
   - Standardizes a lightweight measurement projection (`wall_clock_s`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `backend`, `configured_model`, `resolved_model`, `turns`, `outcome`) consumed by both pytest live assertions and `scripts/sdd/verify_antigravity_coder_live.py`, backed by `AttemptRecord`, `SeatUsageSummary`, and `SpecUsageRecorder`.

### Edge Cases & Error Handling

- **Preview API rejects local function tools or `environment=None`**: Mode C1 probe detects the API error cleanly and records it; `GoogleAntigravityDispatcher` routes through Mode C2 (remote sandbox sync) with explicit `bridge_mode="remote_sync"` metadata, and local `SddCoderEngine` validation catches any code/test errors before merge.
- **Remote sandbox cleanup on timeout or crash**: `delete_environment(env_id)` runs unconditionally inside a shielded `finally` block with a bounded timeout so leaked remote sandboxes never accumulate; cleanup failures log a warning without masking the primary dispatch exception.
- **Path traversal or undeclared files from remote sandbox**: Downloaded paths are validated against `cwd` and the task's declared files; any path containing `..`, escaping `cwd`, or targeting `sdd/tasks/` / `sdd/ledger/` is refused and triggers `fidelity_violation` (never written outside the sub-worktree).
- **Missing usage or USD cost in `agy` CLI `stream-json`**: `AgyUsageCodec` never fabricates `0` tokens or `$0.00`; missing values stay `None` with `cost_source="quota/unavailable"` (`usage_known=False` in `SeatUsageSummary`), while `wall_clock_s` is always measured via `time.monotonic()`.
- **Community `antigravity-cli` snap installed**: Both `RosterProbe` and `GoogleCodingDispatcher` refuse the snap path with an actionable reason pointing to the official install command (`curl -fsSL https://antigravity.google/cli/install.sh | bash`), dropping the seat cleanly rather than crashing mid-wave.
- **Uncommitted edits in sandboxed worktree**: Both `agy --sandbox` and `GoogleAntigravityDispatcher` (Mode C2) leave edits in the sub-worktree working tree rather than running `git commit`; `SddCoderEngine._commit_declared_changes` extracts declared files, rejects undeclared files (`fidelity_violation`), and runs `check_banned_imports` before merge.
- **Missing API key / CLI / network in CI**: All live tests carry `@pytest.mark.live` and skip with explicit reasons when `GEMINI_API_KEY`/`GOOGLE_API_KEY` or official `agy` is absent, keeping default unit test suites 100% deterministic and offline.
- **Model ID mismatch for `google_coding` vs `google_antigravity`**: `google_antigravity` validates `Gemini4Model` IDs (`gemini-4-neon`, `gemini-4-carbon`, `gemini-4-hydrogen`) while `google_coding` accepts `agy models` IDs (`auto`, `gemini-4-carbon-medium`, `gemini-4-neon-medium`, etc.) — each dispatcher validates against its own model family and surfaces clear startup/probe errors on invalid IDs.

---

## Capabilities

### New Capabilities

- `antigravity-live-probe`: Opt-in live capability probe (`pytest -m live`) testing `antigravity-preview-09-2026` (Mode C1 local tools vs Mode C2 remote sandbox sync) and local `agy` CLI (`google_coding`), outputting empirical compatibility, wall-clock, and cost evidence. *If not built*: Implementation would guess whether `antigravity-preview-09-2026` supports local worktree tools or requires remote file sync, risking a broken dispatcher design.
- `google-antigravity-seat`: New `google_antigravity` MCP backend (`GoogleAntigravityDispatcher` + `GoogleAntigravityDispatchProfile`) backed by `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` wired into `DevAgentBackend`, `agent_builder`, `RosterProbe`, `effort`, and `catalog`. *If not built*: Operators cannot use the Gemini `antigravity-preview-09-2026` Managed Agent API as a host-agnostic `sdd-coder` seat or run multiple Antigravity backends simultaneously in the roster.
- `agy-usage-codec`: Stream-event usage/cost/model extractor (`AgyUsageCodec`) and `AfterClientCallEvent` / `AttemptTelemetry` emission for `GoogleCodingDispatcher`, recording `{wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source}` cleanly without budget enforcement. *If not built*: `google_coding` seats remain blind in `sdd-coder` telemetry and cannot meet the wall-clock + cost measurement requirement.
- `antigravity-sdd-coder-live-e2e`: Self-contained `tmp_path` git-repo pytest E2E suite exercising the full `SddCoderToolkit`/`SddCoderEngine` MCP lifecycle with real Antigravity seat(s) implementing real code + passing pytest tests + clean merge + telemetry verification. *If not built*: There is no automated end-to-end proof that Antigravity seats satisfy `sdd-coder`'s fidelity, lint, `DevelopmentOutput`, and merge contracts.
- `antigravity-sdd-worker-verify-script`: Runnable verification harness (`scripts/sdd/verify_antigravity_coder_live.py`) launching a real `parrot mcp-local sdd-coder` server and driving a host-agnostic `sdd-worker` end-to-end (plus optional native `agy` sub-agent parity check), emitting a wall-clock & cost comparison table. *If not built*: The "callable by `sdd-worker` on any host" requirement remains unverified across the real MCP stdio boundary.

### Modified Capabilities

- `sdd-worker-subagents`: Extend `sdd_coder` engine/roster/effort/config (`engine.py` `dispatch_kind="cli"` for `google_coding`/`gemini` and `"api"`/`"sdk"` for `google_antigravity`, `roster.py` snap refusal + `google_antigravity` key rule, `examples/sdd-coder-mcp.yaml` multi-backend Antigravity seat examples).
- `dev-loop-dispatchers`: Harden `GoogleCodingDispatcher` (`PARROT_SDD_AGY_UNATTENDED=1`, snap refusal, `agy`-native `sdd-coder` prompt loading, `set_event_registry_resolver`, `AttemptTelemetry`), update `catalog.py` with `google_antigravity` and current `agy` model IDs.

### Deferred Capabilities

- Deferred: `agy-acp-session-dispatcher` — Persistent `agy acp` JSON-RPC bridge; only justified if `agy --print --output-format stream-json` proves unstable or cold-start latency becomes a bottleneck in multi-task waves.
- Deferred: `antigravity-cost-budget-enforcement` — Hard USD/token caps aborting Antigravity attempts; operator explicitly requested measurement-only (not budget enforcement) for this feature.
- Deferred: `antigravity-reviewer-seat` — Using Antigravity (`agy` or `antigravity-preview-09-2026`) for `sdd-codereview` or `sdd-secondopinion`; explicitly barred by repository policy (`JudgeBackend` / `CLAUDE.md`).

---

## Impact & Integration

| Affected Component | Impact Type | Notes |
|---|---|---|
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py` | modifies | Add `"google_antigravity"` to `DevAgentBackend` Literal (keep reviewer ban intact in `JudgeBackend`). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/google_antigravity.py` | extends (new) | `GoogleAntigravityDispatchProfile` Pydantic v2 model (re-exported from `models/__init__.py`). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | extends (new) | `GoogleAntigravityDispatcher` lazily calling `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` (re-exported from `dispatchers/__init__.py`). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | modifies | Add `PARROT_SDD_AGY_UNATTENDED=1`, snap refusal, `AgyUsageCodec`, `AfterClientCallEvent` + `AttemptTelemetry` emission, `set_event_registry_resolver`, and `agy`-aligned `sdd-coder` prompt loading. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py` | extends (new) | `AgyUsageCodec` leaf module (mirrors `codex_usage.py`, zero provider SDK dependency). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py` | modifies | Wire `"google_antigravity"` in `build_dispatcher`; pass updated defaults for `"google_coding"`. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | modifies | Add `"google_antigravity"` `BackendInfo`; update `"google_coding"` model list. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | modifies | Add `"google_antigravity"` to `_KEY_RULES` (`GEMINI_API_KEY`, `GOOGLE_API_KEY`); add snap refusal check for `"google_coding"`. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py` | modifies | Map `"google_antigravity"` reasoning/thinking effort if supported by profile. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | modifies | Fix `_usage_attribution_for` `dispatch_kind` (`"cli"` for `google_coding`/`gemini`, `"sdk"`/`"in-process"` for `google_antigravity`); ensure wall-clock & `cost_source` propagate cleanly. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` & `summary.py` | depends on / minor extend | Carry optional `cost_usd` / `cost_source` cleanly when present without breaking existing JSONL row size (`MAX_LINE_BYTES = 8192`). |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` | depends on (minor fix only if probe uncovers SDK bug) | Already exposes `run_managed_agent`, `create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`. |
| `examples/sdd-coder-mcp.yaml` | modifies | Document multi-backend Antigravity roster examples (`google_antigravity` + `google_coding`) and corrected effort range for `google_coding`. |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` | extends (new) | `@pytest.mark.live` diagnostic probes + full `SddCoderToolkit`/`SddCoderEngine` E2E test suite in `tmp_path`. |
| `scripts/sdd/verify_antigravity_coder_live.py` | extends (new) | Runnable end-to-end `sdd-worker` ↔ `parrot-sdd-coder` MCP verification harness with wall-clock & cost report. |

---

## Code Context

### User-Provided Code

```python
# Source: user-provided (https://aistudio.google.com/docs/antigravity-agent)
from google import genai

client = genai.Client(http_options={"api_version": "v1beta"})

interaction = client.interactions.create(
    agent="antigravity-preview-09-2026",
    input="Read Hacker News, summarize the top 10 stories, and save the results as a PDF.",
    environment="remote",
)

print(interaction.output_text)
```

### Verified Codebase References

*(Verified against repository HEAD `63ca34e03d` via `sdd-contract-probe` and inline verification.)*

#### Classes & Signatures

```python
# From packages/ai-parrot-client-google/src/parrot/clients/google/models.py:116-130
class Gemini4Model(Enum):  # line 116
    GEMINI_4_NEON = "gemini-4-neon"
    GEMINI_4_HYDROGEN = "gemini-4-hydrogen"
    GEMINI_4_CARBON = "gemini-4-carbon"

class ManagedAgent(Enum):  # line 124
    ANTIGRAVITY = "antigravity-preview-09-2026"  # line 127
    DEEP_RESEARCH = "deep-research-preview-04-2026"
    DEEP_RESEARCH_MAX = "deep-research-max-preview-04-2026"

# From packages/ai-parrot-client-google/src/parrot/clients/google/gemini4.py:74
class GeminiClient(Gemini4RuntimeMixin, Gemini4AgentsMixin, GoogleGenAIClient):
    client_type: str = "gemini"  # line 82
    _default_model: str = Gemini4Model.GEMINI_4_NEON.value  # line 86

# From packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py:19, 177, 349-430
class Gemini4AgentsMixin:  # line 19
    async def run_managed_agent(  # line 177
        self,
        prompt: str,
        *,
        agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY,
        agent_config: Optional[Union[ManagedAgentConfig, Dict[str, Any]]] = None,
        model: Optional[Union[str, Gemini4Model]] = None,
        environment: Optional[Union[str, EnvironmentConfig]] = "remote",
        environment_id: Optional[str] = None,
        previous_interaction_id: Optional[str] = None,
        system_instruction: Optional[str] = None,
        files: Optional[List[Union[str, Path]]] = None,
        media: Optional[Sequence[MediaInput]] = None,
        tools: Optional[List[Dict[str, Any]]] = None,
        background: bool = False,
        max_total_tokens: Optional[int] = None,
        timeout: Optional[float] = None,
        max_iterations: int = 15,
        continuation_token: Optional[str] = None,
        continuation_steps: Optional[Sequence[Any]] = None,
    ) -> AIMessage: ...
    async def create_environment(self, config: EnvironmentConfig) -> Dict[str, Any]: ...  # line 349
    async def upload_environment_file(self, environment_id: str, remote_path: str, file: Union[str, Path, bytes], *, mime_type: Optional[str] = None, overwrite: bool = True) -> Dict[str, Any]: ...  # line 367
    async def download_environment_file(self, environment_id: str, remote_path: str) -> bytes: ...  # line 397
    async def list_environment_files(self, environment_id: str) -> List[Dict[str, Any]]: ...  # line 404
    async def delete_environment(self, environment_id: str) -> None: ...  # line 426

# From packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py:84, 108
class EnvironmentConfig(BaseModel):  # line 84
    type: Literal["remote"] = "remote"
    environment_id: Optional[str] = None
    mode: Optional[Literal["on_demand", "self_hosted"]] = None
    sources: List[EnvironmentSource] = Field(default_factory=list)

class ManagedAgentConfig(BaseModel):  # line 108
    agent: Union[str, ManagedAgent] = ManagedAgent.ANTIGRAVITY
    agent_type: Optional[Literal["antigravity", "deep-research", "dynamic"]] = None
    model: Optional[Union[str, Gemini4Model]] = None
    max_total_tokens: Optional[int] = None
    thinking_summaries: Optional[Literal["auto", "none"]] = None

# From packages/ai-parrot/src/parrot/flows/dev_loop/models/google_coding.py:15-30
class GoogleCodingDispatchProfile(BaseModel):  # line 15
    subagent: Literal["sdd-worker", "sdd-secondopinion", "sdd-research", "sdd-qa", "sdd-planner", "sdd-feedback", "sdd-coder"] = "sdd-worker"
    model: str = "auto"
    agent: Optional[str] = None
    effort: Optional[Literal["low", "medium", "high", "xhigh", "max"]] = None
    mode: Literal["accept-edits", "auto", "plan"] = "accept-edits"
    dangerously_skip_permissions: bool = True
    sandbox: bool = True
    timeout_seconds: int = Field(default=1800, ge=60, le=7200)

# From packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py:264, 338, 517
class GoogleCodingDispatcher:  # line 264
    async def dispatch(self, *, brief: BaseModel, profile: Any, output_model: Type[T], run_id: str, node_id: str, cwd: str, session_host: Optional[SessionHost] = None, labels: Optional[DispatchLabels] = None) -> T: ...  # line 338
    def _build_command(self, *, profile: GoogleCodingDispatchProfile, schema_path: str, prompt: str) -> List[str]: ...  # line 517

# From packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py:173-181
def build_dispatcher(
    spec: DevAgentSpec,
    *,
    redis_url: str,
    max_concurrent: int,
    stream_ttl_seconds: int,
    config_getter: ConfigGetter = _default_config_getter,
) -> Tuple[DevLoopCodeDispatcher, BaseModel]: ...

# From packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py:290, 464, 2445, 3034, 3668
class AttemptTelemetryCollector: ...  # line 290
class SddCoderEngine:  # line 464
    async def prepare_native(self, ...): ...  # line 2445
    async def _commit_declared_changes(self, ...): ...  # line 3034
    def _usage_attribution_for(self, ctx: Any, task: PlannedTask, seat: RosterSeat, *, attempt_uid: str, execution_id: str) -> UsageAttribution: ...  # line 3668 (line 3674 currently hardcodes only "claude"/"claude-code" and "codex")

# From packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:27
class RosterProbe: ...  # line 27

# From packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/toolkit.py:81
class SddCoderToolkit(AbstractToolkit): ...  # line 81

# From packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py:43
class AttemptUsageRow(BaseModel): ...  # line 43

# From packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/summary.py:70
def summarize_job_seats(jobs: Iterable[CoderJob]) -> List[SeatUsageSummary]: ...  # line 70

# From packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/codex_usage.py:14
class CodexUsageCodec: ...  # line 14

# From packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/llm.py:89
class LLMCodeDispatcher: ...  # line 89

# From packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_compat.py:19
class GoogleCompatCodeDispatcher(LLMCodeDispatcher): ...  # line 19
```

#### Verified Imports

```python
# All confirmed working in .venv at HEAD 63ca34e03d:
from parrot.flows.dev_loop.dispatchers import GoogleCodingDispatcher  # dispatchers/__init__.py:26
from parrot.flows.dev_loop.models import GoogleCodingDispatchProfile, DevAgentBackend, DevelopmentOutput, TaskScopedBrief  # models/__init__.py:31, 75-77
from parrot.flows.dev_loop.agent_builder import build_dispatcher  # agent_builder.py:173
from parrot.flows.dev_loop.sdd_coder.roster import RosterProbe  # sdd_coder/roster.py:27
from parrot.flows.dev_loop.sdd_coder.engine import SddCoderEngine, AttemptTelemetryCollector  # sdd_coder/engine.py:290, 464
from parrot.flows.dev_loop.sdd_coder.toolkit import SddCoderToolkit  # sdd_coder/toolkit.py:81
from parrot.flows.dev_loop.sdd_coder.telemetry import AttemptUsageRow  # sdd_coder/telemetry.py:43
from parrot.flows.dev_loop.sdd_coder.summary import summarize_job_seats  # sdd_coder/summary.py:70
from parrot.flows.dev_loop.dispatchers.codex_usage import CodexUsageCodec  # dispatchers/codex_usage.py:14
from parrot.flows.dev_loop.dispatchers.llm import LLMCodeDispatcher  # dispatchers/llm.py:89
from parrot.flows.dev_loop.dispatchers.google_compat import GoogleCompatCodeDispatcher  # dispatchers/google_compat.py:19
from parrot.clients.google import GeminiClient  # ai-parrot-client-google/src/parrot/clients/google/gemini4.py:74
from parrot.clients.google.models import Gemini4Model, ManagedAgent  # ai-parrot-client-google/src/parrot/clients/google/models.py:116, 124
from parrot.clients.google.gemini4_io import ManagedAgentConfig, EnvironmentConfig, EnvironmentSource  # ai-parrot-client-google/src/parrot/clients/google/gemini4_io.py:67, 84, 108
```

#### Key Attributes & Constants

- `DevAgentBackend` → `Literal["claude-code", "codex", "gemini", "nvidia", "grok", "zai", "moonshot", "google_coding", "nova", "google-compat"]` (`packages/ai-parrot/src/parrot/flows/dev_loop/models/base.py:429-431`)
- `_CLI_RULES` → `{"codex": "codex", "google_coding": "agy"}` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:24`)
- `_KEY_RULES` → `{"nova": (...), "google-compat": ("GEMINI_API_KEY", "GOOGLE_API_KEY")}` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py:20-23`)
- `EFFORT_FIELD_BY_BACKEND["google_coding"]` → `"effort"` (`packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py:17`)
- `ManagedAgent.ANTIGRAVITY.value` → `"antigravity-preview-09-2026"` (`packages/ai-parrot-client-google/src/parrot/clients/google/models.py:127`)
- `packages/ai-parrot/src/parrot/observability/cost/pricing/google.json:225-251` — existing pricing entries for `gemini-4-neon`, `gemini-4-hydrogen`, `gemini-4-carbon`
- `.agents/agents/sdd-coder/agent.md` (209 lines) — Antigravity-native `sdd-coder` subagent prompt (`run_command`, `view_file`, `write_file`, `edit_file`)

### Does NOT Exist (Anti-Hallucination)

- ~~`parrot.flows.dev_loop.dispatchers.AntigravityAgentDispatcher`~~ — does not exist in `dev_loop`
- ~~`parrot.flows.dev_loop.dispatchers.GoogleAntigravityDispatcher`~~ — does not exist yet
- ~~`parrot.flows.dev_loop.dispatchers.AgyUsageCodec`~~ — does not exist yet
- ~~`PARROT_SDD_AGY_UNATTENDED` handling inside `dispatchers/google_coding.py`~~ — currently absent (only set in `feature_launcher.py`)
- ~~`AfterClientCallEvent` emission inside `dispatchers/google_coding.py`~~ — currently absent

---

## Parallelism Assessment

- **Internal parallelism**: **Moderate-to-high** after the Phase 0 live capability probe settles the Mode C1 vs C2 contract:
  - Track 1 (`agy_usage.py` + `dispatchers/google_coding.py` hardening + unit tests) is fully independent of Track 2 (`models/google_antigravity.py` + `dispatchers/google_antigravity.py` + unit tests).
  - Track 3 (`sdd_coder` wiring: `models/base.py`, `agent_builder.py`, `roster.py`, `effort.py`, `engine.py`, `catalog.py`, `examples/sdd-coder-mcp.yaml`) integrates both dispatchers once their profiles/constructors are fixed.
  - Track 4 (`test_antigravity_live.py` + `scripts/sdd/verify_antigravity_coder_live.py`) depends on Track 3.
- **Cross-feature independence**: Check active `dev_loop` / `sdd_coder` tasks before starting (`sdd/tasks/active/TASK-6037..6043` touch brief/worker/ledger tooling; shared touchpoints to watch are `sdd_coder/engine.py`, `sdd_coder/roster.py`, `agent_builder.py`, and `models/base.py`).
- **Recommended isolation**: `per-spec` (or `mixed` with `sdd-coder` wave parallelism inside the feature worktree for Tracks 1 & 2 once the Phase 0 probe completes).
- **Rationale**: All tasks touch cohesive `packages/ai-parrot/src/parrot/flows/dev_loop/` files and share `DevAgentBackend` / `engine.py` / `agent_builder.py` wiring; a single feature worktree (`per-spec`) avoids cross-worktree rebase conflicts on `engine.py` while still allowing `sdd-worker` to parallelize the two independent dispatcher tracks into sub-worktrees.

---

## Open Questions

- [ ] **Mode C1 vs Mode C2 for `antigravity-preview-09-2026`**: Does the live `v1beta` Interactions API allow `agent="antigravity-preview-09-2026"` to invoke custom client-side local function tools (`tools=[...]`) via `GeminiClient.run_managed_agent()`, or does it strictly execute inside Google's `environment="remote"` sandbox? *(To be answered empirically by the Phase 0 live probe before implementing `GoogleAntigravityDispatcher`.)* — *Owner: Engineering (Phase 0 Spike)*
- [ ] **Exact `agy 1.5.24` `stream-json` usage/cost fields**: Does `agy --print --output-format stream-json` emit token counts (`input_tokens`/`output_tokens`) or cost metadata in its terminal `result` event on `1.5.24`, or is account-quota billing omitted? *(To be captured as a fixture during the Phase 0 live probe to lock `AgyUsageCodec` parsing.)* — *Owner: Engineering (Phase 0 Spike)*
- [ ] **Strong-model eligibility (`complexity.strong_models`)**: Should `google_antigravity` (`gemini-4-neon`) and/or `google_coding` (`gemini-4-neon-high`) be eligible as strong-model candidates for `complex`/`unknown` tasks in `examples/sdd-coder-mcp.yaml`, or start as `standard`-tier seats until live pass-rate metrics are collected? — *Owner: Jesus Lara*
- [ ] **Default model env vars for live suite**: Confirm default live test models — e.g. `PARROT_LIVE_ANTIGRAVITY_API_MODEL=gemini-4-carbon` (fast/low-cost Gemini 4 model for `antigravity-preview-09-2026`) and `PARROT_LIVE_AGY_MODEL=gemini-4-carbon-medium` (or `auto`) for `google_coding`. — *Owner: Jesus Lara*
