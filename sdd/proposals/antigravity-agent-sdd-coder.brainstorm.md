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
- **Wall-clock and cost measurement (measurement-only, no budget blocking)**: Every live-test measurement and attempt telemetry row MUST expose `{wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source, cost_coverage}` (mapping existing `duration_s` and provider token fields at the report boundary) without aborting runs on a cost cap. Missing token counts or USD cost remain `null`, with explicit provenance such as `cost_source="quota/unavailable"`. Token-price calculations are estimates (`cost_source="pricing_table_estimate"`, `cost_coverage="model_tokens_only"`), never an asserted total bill. Provider-reported costs retain their documented coverage; unknown tool charges or incomplete usage MUST remain visible in reports and aggregates.
- **Strict isolation & opt-in live execution**:
  - Pytest live E2E tests MUST run in a self-contained temporary git repository/worktree under `tmp_path`, marked `@pytest.mark.live`, and require `PARROT_TEST_LIVE_ANTIGRAVITY=1`. A module-local skip gate MUST run before provider construction, credential loading, subprocess launch, or network activity. Neither installed credentials nor `-m live` alone enables execution; markers alone do not exclude tests in this repository. After opt-in, skip cleanly when credentials or the `agy` binary are absent.
  - Full live `sdd-worker` orchestration smoke verification MUST be delivered as a runnable script under `scripts/`.
- **Coding seat only (reviewer ban preserved)**: Antigravity (`agy` and `antigravity-preview-09-2026`) remains strictly barred from all reviewer/judge roles (`JudgeBackend`, `CLAUDE.md` / `models/base.py:972`).
- **Lazy provider imports (FEAT-523)**: `packages/ai-parrot` MUST NOT add a top-level dependency or top-level import on `google-genai` or `parrot.clients.google`; provider imports stay lazy inside factory/dispatcher methods.
- **Shared environment protection**: Before any unattended `agy` spawn, require a current, runnable managed permission hook in the actual attempt checkout, reusing `feature_launcher._require_agy_hooks()` (or a shared extraction preserving its checks). Missing, stale, or unrunnable hooks MUST fail closed before `--dangerously-skip-permissions` is used. Also set `PARROT_SDD_AGY_UNATTENDED=1`, refuse the community snap build (`docs/sdd/AGY.md` §4–§5), and never mutate the main checkout's `.venv`. The environment flag does not install or activate a missing hook; disposable fixtures MUST provision the hook configuration and launcher.
- **Remote change fidelity**: Mode C2 MUST compare a complete remote project manifest against the uploaded baseline before filtering downloads. Reject undeclared project changes, changes to read-only contract files, and protected paths; only a separate, explicitly designated scratch directory is exempt. An incomplete manifest is a failed attempt, not evidence that the remote diff is clean.

---

## Options Explored

### Option A: Dual-Backend Antigravity Architecture (`google_antigravity` API Seat + Hardened `google_coding` CLI Seat) with Diagnostic Probe & Two-Tier Live E2E Harness

Build a **live capability probe first** to determine how `antigravity-preview-09-2026` behaves on local coding tasks, then support **both** Antigravity MCP backends simultaneously in `sdd-coder` alongside full live E2E verification:

1. **Diagnostic Live Probe (`PARROT_TEST_LIVE_ANTIGRAVITY=1 pytest -m live`)**: Probes `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` in two execution modes:
   - **Mode C1 (Foreground Local-Tool Bridge)**: Passes cwd-confined local function tools (`read_file`, `write_file`, `edit_file`, `run_command`, `run_validation`) to `run_managed_agent(..., environment=None | "remote", tools=...)` so the managed agent operates directly inside the local git sub-worktree via `Gemini4RuntimeMixin._run_rounds()`.
   - **Mode C2 (Remote Sandbox Sync Bridge)**: Provisions a remote sandbox (`create_environment`), uploads task + contract/target files (`upload_environment_file`), records a baseline manifest, and executes `antigravity-preview-09-2026` in `environment="remote"` / `environment_id`. Validates the complete remote project diff before downloading declared changes (`list_environment_files` / `download_environment_file`) into the local git sub-worktree, then cleans up (`delete_environment`).
2. **New `google_antigravity` Backend**: Adds `GoogleAntigravityDispatchProfile` + `GoogleAntigravityDispatcher` using the mode proven by the probe (preferring C1 local tools if supported, falling back to C2 remote-sandbox file sync + local `SddCoderEngine` validation). Registers `"google_antigravity"` in `DevAgentBackend`, `agent_builder.py`, `roster.py` (`_KEY_RULES` for `GEMINI_API_KEY`/`GOOGLE_API_KEY`), `effort.py`, and `catalog.py`. Routes the client's existing `AfterClientCallEvent` usage to the run registry, with `CostCalculator` model-token estimates from `google.json`, explicit cost coverage, and terminal `AttemptTelemetry`.
3. **Hardened `google_coding` Backend (Local `agy` CLI)**: Fixes all 6 verified gaps in `GoogleCodingDispatcher` and `sdd_coder`:
   - Classifies `google_coding` (and `gemini`) as `dispatch_kind = "cli"` in `SddCoderEngine._usage_attribution_for`.
   - Adds `AgyUsageCodec` + `AfterClientCallEvent` + `AttemptTelemetry` emission (extracting tokens/cost when emitted by `agy 1.5.24` `stream-json`, or recording `cost_usd=None, cost_source="quota/unavailable"`).
   - Requires a current runnable permission hook in the actual attempt checkout before `_create_process`, injects `PARROT_SDD_AGY_UNATTENDED=1`, and enforces official-binary snap refusal in both `GoogleCodingDispatcher` and `RosterProbe`.
   - Aligns `sdd-coder` prompt loading with `agy` tool names (`run_command`, `view_file`, `write_file`, `edit_file`) and refreshes `catalog.py` / `examples/sdd-coder-mcp.yaml`.
4. **Two-Tier Live Verification**:
   - **Tier 1 (`PARROT_TEST_LIVE_ANTIGRAVITY=1 pytest -m live`)**: Runs full `SddCoderToolkit`/`SddCoderEngine` lifecycle (`coder_begin_execution` → `coder_plan` → `coder_run_chunk` → `coder_wait` → fidelity + lint + `coder_merge` → `coder_cleanup` → `coder_end_execution`) in an isolated `tmp_path` git repo for each enabled Antigravity backend (`google_antigravity`, `google_coding`), reporting wall-clock and cost metrics with provenance and coverage.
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
- Provider-reported token usage when available, with model-token cost estimates via `CostCalculator` + `google.json`; tool charges and incomplete usage are identified separately.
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
- **Enables simultaneous multi-backend rosters**: Operators can configure both `google_antigravity` (API-billed, provider token telemetry and qualified USD estimates, zero CLI install) and `google_coding` (local `agy` CLI, full local `.venv` & `pytest` access) in `kwargs.roster` at the same time — giving `sdd-coder` distinct Antigravity seats per parallel wave.
- **Acceptable tradeoff**: We accept **High** (vs Medium) effort and maintaining two thin dispatchers (~250–350 LOC each) in exchange for empirical certainty, full host-agnostic coverage, and eliminating 6 concrete bugs already sitting in `GoogleCodingDispatcher` / `sdd_coder`.

---

## Feature Description

### User-Facing Behavior

1. **Roster configuration (`examples/sdd-coder-mcp.yaml` / `.parrot/mcp-toolkits.yaml`)**:
   - Operators can configure one or both Antigravity seats in `sdd-coder`'s `kwargs.roster`:
     - `backend: google_antigravity` (model: e.g. `gemini-4-carbon` or `gemini-4-neon`, backed by `ManagedAgent.ANTIGRAVITY` / `antigravity-preview-09-2026` via `GEMINI_API_KEY` or `GOOGLE_API_KEY` in `env/.env`).
     - `backend: google_coding` (model: e.g. `auto`, `gemini-4-carbon-medium`, or `gemini-4-neon-medium`, backed by official local `agy` CLI).
   - Both seats are probed automatically on the first `coder_plan` call and report clear unavailability reasons if credentials/CLI/snap checks fail. Hook preflight runs again in each actual CLI attempt checkout immediately before spawn. Seats appear in `coder_status`/`coder_wait` summaries (`SeatUsageSummary`) with wall-clock duration, token totals, and USD cost (or `null` when unavailable), including cost provenance and coverage.
2. **Host-agnostic `sdd-worker` execution**:
   - Whether `sdd-worker` runs under Claude Code, Codex, or Google Antigravity (`agy`), it calls the standard `parrot-sdd-coder` MCP tools (`coder_begin_execution` → `coder_plan` → `coder_run_chunk` → `coder_wait` → `coder_merge` → `coder_cleanup` → `coder_end_execution`) without host-specific branching.
3. **Opt-in live E2E pytest suite (`PARROT_TEST_LIVE_ANTIGRAVITY=1 pytest -m live`)**:
   - Runs diagnostic capability probes (`antigravity-preview-09-2026` Mode C1 vs C2, and local `agy`) plus full `SddCoderEngine`/`SddCoderToolkit` end-to-end coding tests in an isolated `tmp_path` git repository.
   - Requires the explicit opt-in flag even when credentials and `agy` are installed; collection performs no provider calls or subprocess launches. Configurable via environment variables (`PARROT_LIVE_AGY_MODEL`, `PARROT_LIVE_ANTIGRAVITY_API_MODEL`). After opt-in, skips cleanly when `GEMINI_API_KEY`/`GOOGLE_API_KEY` or official `agy` is missing. CLI fixtures install the managed hook configuration and runnable launcher in the disposable repository before dispatch.
4. **Runnable `sdd-worker` verification script (`scripts/sdd/verify_antigravity_coder_live.py`)**:
   - Explicit script invocation opts into live execution. Provisions a disposable temp git repo with a realistic mini-feature (1–2 Python tasks requiring real code + pytest tests), installs the CLI hook configuration and launcher when needed, launches a real `parrot mcp-local sdd-coder` server, and drives an end-to-end `sdd-worker` run (with `--backend google_antigravity|google_coding|both` and optional `--native-agy`). Saves JSON/Markdown measurement reports (`wall_clock_s`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `cost_coverage`, `outcome`, `tests_passed`) and logs under `artifacts/logs/`, labeling estimates and partial totals visibly.

### Internal Behavior

1. **Live Capability Probe (Phase 0 / Spike Gate)**:
   - Exercises `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` against the live `v1beta` Interactions API:
     - **Probe C1**: Registers a minimal local read/write function tool with `environment=None` and with `environment="remote"` to verify whether `antigravity-preview-09-2026` invokes client-side local tools via `_run_rounds()`.
     - **Probe C2**: Provisions a remote environment (`create_environment`), uploads a Python stub + test file and read-only contract fixture (`upload_environment_file`), records their baseline manifest, and asks `antigravity-preview-09-2026` to edit/create the target files and return structured `DevelopmentOutput` JSON. Lists and validates the complete remote project diff before downloading permitted changes, then deletes the environment (`delete_environment`). Probe evidence must establish complete listing and content-hash comparison, not just successful retrieval of named outputs.
     - **Probe A**: Provisions the managed hook configuration and launcher in a temp worktree, passes `_require_agy_hooks()` against that checkout, then runs `agy --print ... --output-format stream-json --json-schema ... --sandbox --dangerously-skip-permissions` under `PARROT_SDD_AGY_UNATTENDED=1` to verify stream event schema, usage/cost fields in `agy 1.5.24`, and tool execution under `parrot-sdd-permissions`.
2. **`GoogleAntigravityDispatcher` (`backend: google_antigravity`)**:
   - Lazily imports `GeminiClient`, `ManagedAgent`, `ManagedAgentConfig`, `EnvironmentConfig`, `EnvironmentSource` from `parrot.clients.google` (preserving FEAT-523 isolation).
   - Enforces `WORKTREE_BASE_PATH` containment on `cwd`.
   - Builds the `sdd-coder` prompt (`load_subagent_definition("sdd-coder")` + `load_project_conventions(cwd)` + `TaskScopedBrief` + `DevelopmentOutput` JSON schema).
   - Executes using the probe-validated bridge:
     - If **C1 (local tools)** works: binds cwd-confined read/write/edit/run_command/run_validation tools (reusing `worktree_environment` & `test_scope.guard` protections) and runs `GeminiClient.run_managed_agent(...)` in foreground mode.
     - If **C2 (remote sandbox sync)** is required: snapshots declared MODIFY + referenced contract files into a dedicated remote project root, recording normalized paths, file types, sizes, content hashes, and write permissions in a baseline manifest. Designates a separate scratch root that cannot overlap project paths or resolve through links into them. After `run_managed_agent(..., environment_id=env_id)`, enumerates the complete project tree and compares additions, modifications, and deletions against the baseline **before selecting downloads**. Rejects any change outside declared writable paths, including edits/deletions of uploaded contract files, protected SDD paths, and unsafe links or traversal. Declared deletions must either be explicitly supported by the bridge or rejected with a clear unsupported-operation error; they must never disappear silently. Applies size/count bounds to enumeration and downloads; incomplete listings or unverifiable hashes fail closed. Only after the full diff passes are declared CREATE/MODIFY results staged for local application under `cwd`. Attempts remote cleanup in `finally`; the engine's mandatory task-tier validation still gates merge.
   - Injects the run's event registry into `GeminiClient` so its existing `_lifecycle()` / `_finish_call()` emission reaches `SpecUsageRecorder` / `UsageRecordingSubscriber`; the dispatcher MUST NOT emit a duplicate `AfterClientCallEvent` for that same call. Emits terminal `AttemptTelemetry` through `session_host.on_attempt_telemetry()` on success and failure, carrying token counts and the cost fields defined below. The engine collector owns attempt wall-clock `duration_s`.
   - Parses and validates `DevelopmentOutput` from the final response text.
3. **`GoogleCodingDispatcher` & `sdd_coder` Hardening (`backend: google_coding`)**:
   - Updates `SddCoderEngine._usage_attribution_for` (`engine.py:3674`) so `google_coding` (and `gemini`) emit `dispatch_kind="cli"`.
   - Adds `AgyUsageCodec` (mirroring `CodexUsageCodec`) to parse token/usage/cost/model/turn metadata from `agy 1.5.24` `stream-json` events and emit `AfterClientCallEvent` via `set_event_registry_resolver`. Uses the terminal `on_attempt_telemetry()` hook for cost provenance on every exit path; `DispatchCompleted` may retain its existing success-only `total_cost_usd` projection without becoming the provenance transport. Missing quota billing stays unavailable; model-token pricing must not be presented as the CLI account's actual charge.
   - Reuses `_require_agy_hooks()` immediately before spawning in the actual attempt `cwd`, failing closed for missing/stale/unrunnable hooks; sets `PARROT_SDD_AGY_UNATTENDED=1` in `GoogleCodingDispatcher._create_process`. Adds snap-binary refusal in both `GoogleCodingDispatcher` and `RosterProbe._probe_one` (reusing `feature_launcher`'s snap check). Roster-level availability never substitutes for the attempt-checkout hook preflight.
   - Ensures `GoogleCodingDispatcher._build_agy_prompt` supplies Antigravity-native tool instructions (from `.agents/agents/sdd-coder/agent.md` or packaged `sdd/_assets/agents/agents/sdd-coder/agent.md`) when `profile.subagent == "sdd-coder"`, rather than Claude's `Bash`/`Read`/`Write` wording.
   - Updates `SddCoderEngine._commit_declared_changes` compatibility so uncommitted edits from either `google_antigravity` or `google_coding` (when `.git` is read-only under sandbox) are cleanly extracted, linted (`TID251`), fidelity-checked, and committed on the attempt branch.
4. **Measurement Schema (Non-Blocking)**:
   - Extends `models/telemetry.py:AttemptTelemetry` with nullable `total_cost_usd` and explicit `cost_source` / `cost_coverage` fields (legacy defaults: `null`, `"unavailable"`, `"unknown"`). Existing `provider_input_tokens` / `provider_output_tokens` remain nullable; do not pass undeclared cost or duration fields to Pydantic and rely on them surviving.
   - Defines one durable path: dispatcher terminal `on_attempt_telemetry()` → `AttemptTelemetryCollector.record()` → `AttemptRecord.usage` (`total_cost_usd`, `cost_source`, `cost_coverage`) → job journal → `AttemptUsageRow` and `SeatUsageSummary` → MCP and live reports. Update the collector explicitly to copy these fields on success, failure, and cancellation; exceptions before dispatch keep unavailable defaults. The completion event and terminal telemetry describe the same consumption and MUST NOT be summed twice. Existing successful `DispatchCompleted.total_cost_usd` values remain a fallback for older dispatchers, with unknown coverage.
   - Adds optional cost fields to persisted attempt rows and provenance/coverage fields to `SeatUsageSummary`. Keeps `AttemptRecord.usage` as the existing dictionary transport; no parallel incompatible cost representation is needed. Old journals without these keys must still load. The report boundary maps `duration_s` → `wall_clock_s`, provider token counters → `input_tokens` / `output_tokens`, and `total_cost_usd` → `cost_usd`.
   - `cost_source` distinguishes `"provider"`, `"pricing_table_estimate"`, `"quota/unavailable"`, `"unavailable"`, and aggregated `"mixed"`. `cost_coverage` distinguishes `"model_tokens_only"`, `"total_reported"`, `"partial"`, and `"unknown"`; use `"total_reported"` only when the provider documents that scope. Token-only estimates exclude unmeasured tool fees. Incomplete token usage is `"partial"`; absent usage is not a zero-cost estimate. Reports retain the pricing revision and any known excluded charge categories alongside estimates.
   - Seat aggregation preserves known subtotals but marks missing attempts or differing coverage as `"partial"`; mixed provenance becomes `"mixed"`. All-unavailable costs remain `null`. Reports label partial subtotals and estimates, and never describe them as the complete billed total. Apply the same rule to retries and failed attempts.
   - Standardizes the live report projection (`wall_clock_s`, `input_tokens`, `output_tokens`, `cost_usd`, `cost_source`, `cost_coverage`, `backend`, `configured_model`, `resolved_model`, `turns`, `outcome`). Provider usage events remain the durable call-level evidence; terminal telemetry supplies the attempt projection without emitting additional billable-call events.
   - Billing basis: Google's [Antigravity documentation](https://aistudio.google.com/docs/antigravity-agent#availability-and-pricing) describes model-token and tool usage charges; [tool pricing](https://aistudio.google.com/docs/pricing#pricing-for-tools) includes Search charges. Existing `google.json` model rates alone therefore support a qualified token estimate, not a guaranteed total bill. Phase 0 records enabled tools and available usage fields to establish coverage.

### Edge Cases & Error Handling

- **Preview API rejects local function tools or `environment=None`**: Mode C1 probe detects the API error cleanly and records it; `GoogleAntigravityDispatcher` routes through Mode C2 (remote sandbox sync) with explicit `bridge_mode="remote_sync"` metadata, and local `SddCoderEngine` validation catches any code/test errors before merge.
- **Remote sandbox cleanup on timeout or crash**: `delete_environment(env_id)` runs unconditionally inside a shielded `finally` block with a bounded timeout so leaked remote sandboxes never accumulate; cleanup failures log a warning without masking the primary dispatch exception.
- **Path traversal or undeclared files from remote sandbox**: Validate the complete remote project diff before filtering downloads. Modified/deleted read-only contract files and undeclared additions trigger `fidelity_violation` even if they would never be downloaded. Validate local destination containment and protected paths independently before applying any file. Scratch exemptions apply only to the separate designated scratch root; links cannot extend that exemption into the project. Incomplete inventory or exceeded bounds prevents sync and merge.
- **Missing usage or USD cost in `agy` CLI `stream-json`**: `AgyUsageCodec` never fabricates `0` tokens or `$0.00`; missing costs stay `None` with `cost_source="quota/unavailable"`, `cost_coverage="unknown"`. `SeatUsageSummary.usage_known` describes token availability independently of USD availability. Attempt `duration_s` is measured via `time.monotonic()` and projected as `wall_clock_s`.
- **Missing, stale, or unrunnable CLI hook**: Refuse dispatch before starting `agy`, identifying the attempt checkout and installation remedy. A valid main-checkout hook does not satisfy this preflight for a different attempt checkout. Live fixture setup must provision and verify the actual configuration rather than bypassing preflight.
- **Community `antigravity-cli` snap installed**: Both `RosterProbe` and `GoogleCodingDispatcher` refuse the snap path with an actionable reason pointing to the official install command (`curl -fsSL https://antigravity.google/cli/install.sh | bash`), dropping the seat cleanly rather than crashing mid-wave.
- **Uncommitted edits in sandboxed worktree**: Both `agy --sandbox` and `GoogleAntigravityDispatcher` (Mode C2) leave edits in the sub-worktree working tree rather than running `git commit`; `SddCoderEngine._commit_declared_changes` extracts declared files, rejects undeclared files (`fidelity_violation`), and runs `check_banned_imports` before merge.
- **Default tests with credentials already installed**: The module-local `PARROT_TEST_LIVE_ANTIGRAVITY == "1"` gate skips before provider/CLI activity regardless of credentials or marker selection. Once explicitly enabled, missing credentials or official CLI produce clear prerequisite skips; authentication, network, or protocol failures during an attempted probe are recorded as failures, not silently counted as successful verification.
- **Model ID mismatch for `google_coding` vs `google_antigravity`**: `google_antigravity` validates `Gemini4Model` IDs (`gemini-4-neon`, `gemini-4-carbon`, `gemini-4-hydrogen`) while `google_coding` accepts `agy models` IDs (`auto`, `gemini-4-carbon-medium`, `gemini-4-neon-medium`, etc.) — each dispatcher validates against its own model family and surfaces clear startup/probe errors on invalid IDs.

### Required Verification for Review Fixes

- **Hook preflight**: Deterministic tests cover absent, stale, and unrunnable hooks in the attempt checkout and assert that no CLI process starts; a valid main-checkout hook cannot mask a broken attempt hook. The live fixture verifies the installed hook with a harmless command outside the permitted checkout and confirms denial.
- **Live opt-in**: With credentials and a discoverable CLI present but the flag unset (or set to `0`), ordinary pytest and `pytest -m live` both skip these tests without constructing a provider or launching a process. Collection remains offline even when the flag is `1`; explicit opt-in plus missing prerequisites skips clearly.
- **Telemetry round trips**: Test success, failure after usage, cancellation, legacy journal loading, and MCP/JSONL/report serialization. Assert cost provenance and coverage survive the entire transport, absent values stay `null`, each API call emits usage once, and mixed known/unknown attempt costs remain labeled partial. Retain the JSONL line-size bound.
- **Remote fidelity**: Inject a contract-file modification/deletion and an undeclared addition alongside a valid target edit; each must block all local application before download filtering. Verify designated scratch files are permitted, scratch links cannot bypass project rules, and truncated listings/size-limit failures block sync.
- **Cost reporting**: Fixtures distinguish token-only estimates, documented provider totals, quota-unavailable costs, and runs with unmeasured tool fees. Assert that neither reports nor seat totals label partial estimates as exact billed totals.

---

## Capabilities

### New Capabilities

- `antigravity-live-probe`: Explicitly gated live capability probe (`PARROT_TEST_LIVE_ANTIGRAVITY=1 pytest -m live`) testing `antigravity-preview-09-2026` (Mode C1 local tools vs Mode C2 remote sandbox sync) and local `agy` CLI (`google_coding`), outputting empirical compatibility, wall-clock, and qualified cost evidence. *If not built*: Implementation would guess whether `antigravity-preview-09-2026` supports local worktree tools or requires remote file sync, risking a broken dispatcher design.
- `google-antigravity-seat`: New `google_antigravity` MCP backend (`GoogleAntigravityDispatcher` + `GoogleAntigravityDispatchProfile`) backed by `GeminiClient.run_managed_agent(agent=ManagedAgent.ANTIGRAVITY)` wired into `DevAgentBackend`, `agent_builder`, `RosterProbe`, `effort`, and `catalog`. *If not built*: Operators cannot use the Gemini `antigravity-preview-09-2026` Managed Agent API as a host-agnostic `sdd-coder` seat or run multiple Antigravity backends simultaneously in the roster.
- `agy-usage-codec`: Stream-event usage/cost/model extractor (`AgyUsageCodec`) and `AfterClientCallEvent` / `AttemptTelemetry` emission for `GoogleCodingDispatcher`, transporting cost provenance and coverage through persisted attempts into `{wall_clock_s, input_tokens, output_tokens, cost_usd, cost_source, cost_coverage}` reports without budget enforcement. *If not built*: `google_coding` seats remain blind in `sdd-coder` telemetry and cannot meet the wall-clock + cost measurement requirement.
- `antigravity-sdd-coder-live-e2e`: Self-contained `tmp_path` git-repo pytest E2E suite exercising the full `SddCoderToolkit`/`SddCoderEngine` MCP lifecycle with real Antigravity seat(s) implementing real code + passing pytest tests + clean merge + telemetry verification. *If not built*: There is no automated end-to-end proof that Antigravity seats satisfy `sdd-coder`'s fidelity, lint, `DevelopmentOutput`, and merge contracts.
- `antigravity-sdd-worker-verify-script`: Runnable verification harness (`scripts/sdd/verify_antigravity_coder_live.py`) launching a real `parrot mcp-local sdd-coder` server and driving a host-agnostic `sdd-worker` end-to-end (plus optional native `agy` sub-agent parity check), emitting a wall-clock & cost comparison table. *If not built*: The "callable by `sdd-worker` on any host" requirement remains unverified across the real MCP stdio boundary.

### Modified Capabilities

- `sdd-worker-subagents`: Extend `sdd_coder` engine/roster/effort/config (`engine.py` `dispatch_kind="cli"` for `google_coding`/`gemini` and `"api"`/`"sdk"` for `google_antigravity`, `roster.py` snap refusal + `google_antigravity` key rule, `examples/sdd-coder-mcp.yaml` multi-backend Antigravity seat examples).
- `dev-loop-dispatchers`: Harden `GoogleCodingDispatcher` (attempt-checkout hook preflight, `PARROT_SDD_AGY_UNATTENDED=1`, snap refusal, `agy`-native `sdd-coder` prompt loading, `set_event_registry_resolver`, terminal `AttemptTelemetry`), update `catalog.py` with `google_antigravity` and current `agy` model IDs.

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
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_antigravity.py` | extends (new) | Lazy `GeminiClient` integration, existing client-event registry injection, terminal telemetry, and C2 baseline/complete-manifest validation before filtered sync (re-exported from `dispatchers/__init__.py`). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/google_coding.py` | modifies | Require runnable managed hooks in attempt `cwd` before spawn; add unattended flag, snap refusal, `AgyUsageCodec`, usage events, terminal telemetry, registry resolver, and `agy` prompt loading. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py` | depends on | Reuse `_require_agy_hooks()` and snap checks; any shared extraction must preserve existing launcher behavior. |
| `docs/sdd/AGY.md` | modifies | Document guarded `google_coding` attempts as an additional supported unattended entry point only with the same hook preflight and protection requirements. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/dispatchers/agy_usage.py` | extends (new) | `AgyUsageCodec` leaf module (mirrors `codex_usage.py`, zero provider SDK dependency). |
| `packages/ai-parrot/src/parrot/flows/dev_loop/agent_builder.py` | modifies | Wire `"google_antigravity"` in `build_dispatcher`; pass updated defaults for `"google_coding"`. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/catalog.py` | modifies | Add `"google_antigravity"` `BackendInfo`; update `"google_coding"` model list. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/roster.py` | modifies | Add `"google_antigravity"` to `_KEY_RULES` (`GEMINI_API_KEY`, `GOOGLE_API_KEY`); add snap refusal check for `"google_coding"`. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/effort.py` | modifies | Map `"google_antigravity"` reasoning/thinking effort if supported by profile. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/models/telemetry.py` | modifies | Add nullable `total_cost_usd`, provenance, and coverage to `AttemptTelemetry` with backward-compatible defaults. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/session_state.py` | modifies | Extend `SeatUsageSummary` with cost provenance/coverage. Keep `DispatchCompleted`'s existing success-cost projection; full attempt provenance travels via terminal telemetry. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/models.py` | depends on | Preserve `AttemptRecord.usage` dictionary transport and old-journal compatibility; store cost keys there without a duplicate parallel model. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py` | modifies | Fix dispatch attribution; explicitly copy terminal cost/provenance/coverage into `AttemptRecord.usage` on every exit path, with completion-event fallback and no double counting. Keep collector-owned `duration_s`. |
| `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/telemetry.py` & `summary.py` | modifies | Extend `AttemptUsageRow` cost fields and seat aggregation, preserving partial/mixed coverage, legacy loading, nullable unknown values, and `MAX_LINE_BYTES = 8192`. |
| `packages/ai-parrot-client-google/src/parrot/clients/google/gemini4_agents.py` | depends on (minor fix only if probe uncovers SDK bug) | Already exposes `run_managed_agent`, `create_environment`, `upload_environment_file`, `download_environment_file`, `list_environment_files`, `delete_environment`. |
| `examples/sdd-coder-mcp.yaml` | modifies | Document multi-backend Antigravity roster examples (`google_antigravity` + `google_coding`) and corrected effort range for `google_coding`. |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_live.py` | extends (new) | Module-local explicit opt-in gate before side effects, live probes and full E2E suite in `tmp_path`, with installed CLI hooks and complete remote manifests. |
| `packages/ai-parrot/tests/flows/dev_loop/test_antigravity_review_guards.py` | extends (new) | Deterministic hook-preflight, live-opt-in, remote-manifest, event-deduplication, and cost-coverage tests; no paid calls. |
| `packages/ai-parrot/tests/flows/dev_loop/sdd_coder/test_antigravity_telemetry.py` | extends (new) | Round-trip terminal cost/provenance through collector, journal, JSONL, seat summary, and report; cover failures, cancellation, legacy rows, mixed coverage, and row-size limits. |
| `scripts/sdd/verify_antigravity_coder_live.py` | extends (new) | Explicitly invoked MCP verification harness; provision CLI hooks and save reports with cost provenance/coverage under `artifacts/logs/`. |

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
  - Track 3 (`sdd_coder` wiring: `models/base.py`, `models/telemetry.py`, `session_state.py`, `agent_builder.py`, `roster.py`, `effort.py`, `engine.py`, `telemetry.py`, `summary.py`, `catalog.py`, `examples/sdd-coder-mcp.yaml`) integrates both dispatchers once their profiles/constructors and terminal telemetry contracts are fixed. Agree on the shared telemetry fields before Tracks 1 and 2 implement emission.
  - Track 4 (live suite, deterministic review-guard/telemetry tests, and `scripts/sdd/verify_antigravity_coder_live.py`) depends on Track 3 and verifies every review-fix criterion above.
- **Cross-feature independence**: Check active `dev_loop` / `sdd_coder` tasks before starting (`sdd/tasks/active/TASK-6037..6043` touch brief/worker/ledger tooling; shared touchpoints to watch are `sdd_coder/engine.py`, `sdd_coder/roster.py`, `agent_builder.py`, and `models/base.py`).
- **Recommended isolation**: `per-spec` (or `mixed` with `sdd-coder` wave parallelism inside the feature worktree for Tracks 1 & 2 once the Phase 0 probe completes).
- **Rationale**: All tasks touch cohesive `packages/ai-parrot/src/parrot/flows/dev_loop/` files and share `DevAgentBackend` / `engine.py` / `agent_builder.py` wiring; a single feature worktree (`per-spec`) avoids cross-worktree rebase conflicts on `engine.py` while still allowing `sdd-worker` to parallelize the two independent dispatcher tracks into sub-worktrees.

---

## Open Questions

- [ ] **Mode C1 vs Mode C2 for `antigravity-preview-09-2026`**: Does the live `v1beta` Interactions API allow `agent="antigravity-preview-09-2026"` to invoke custom client-side local function tools (`tools=[...]`) via `GeminiClient.run_managed_agent()`, or does it strictly execute inside Google's `environment="remote"` sandbox? *(To be answered empirically by the Phase 0 live probe before implementing `GoogleAntigravityDispatcher`.)* — *Owner: Engineering (Phase 0 Spike)*
- [ ] **Exact `agy 1.5.24` `stream-json` usage/cost fields**: Does `agy --print --output-format stream-json` emit token counts (`input_tokens`/`output_tokens`) or cost metadata in its terminal `result` event on `1.5.24`, or is account-quota billing omitted? *(To be captured as a fixture during the Phase 0 live probe to lock `AgyUsageCodec` parsing.)* — *Owner: Engineering (Phase 0 Spike)*
- [x] **Strong-model eligibility (`complexity.strong_models`)**: Should `google_antigravity` (`gemini-4-neon`) and/or `google_coding` (`gemini-4-neon-high`) be eligible as strong-model candidates for `complex`/`unknown` tasks in `examples/sdd-coder-mcp.yaml`, or start as `standard`-tier seats until live pass-rate metrics are collected? — *Owner: Jesus Lara*: both seats are eligible (`google_antigravity` / `gemini-4-neon`, `google_coding` / `gemini-4-neon-high`).
- [x] **Default model env vars for live suite**: Confirm default live test models — e.g. `PARROT_LIVE_ANTIGRAVITY_API_MODEL=gemini-4-carbon` (fast/low-cost Gemini 4 model for `antigravity-preview-09-2026`) and `PARROT_LIVE_AGY_MODEL=gemini-4-carbon-medium` (or `auto`) for `google_coding`. — *Owner: Jesus Lara*: `PARROT_LIVE_ANTIGRAVITY_API_MODEL=gemini-4-neon`, `PARROT_LIVE_AGY_MODEL=gemini-4-neon-medium`.
