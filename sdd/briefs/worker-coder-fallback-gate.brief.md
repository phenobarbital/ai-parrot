---
kind: brief
slug: worker-coder-fallback-gate
key: worker-coder-fallback-gate
base_branch: dev
source:
  type: text
  ref: "operator report 2026-12-15: the FEAT-996 sdd-worker printed 'parrot-sdd-coder unavailable (its tools aren't in my toolset) — falling back to the sequential loop' while the server was still connecting; requirement: the worker must never fall back unless it has been verified that parrot-sdd-coder does not connect — guaranteed, not prompt-only"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: "2026-12-15"
---

# Brief: sdd-worker falls back to the sequential loop only after a verified parrot-sdd-coder failure

## Problem

FEAT-996 worker transcript, 2026-12-15 (session `4329823f-9114-4829-b6dc-78839bb48715`):

- 00:09:53 UTC — session starts with the initial prompt `run FEAT-996`; `parrot-sdd-coder` is listed among the MCP
  servers that are "still connecting".
- 00:10:02 — the worker prints `⚠️ parrot-sdd-coder unavailable (its tools aren't in my toolset) — falling back to
  the sequential loop`.
- 00:10:08 — the `mcp__parrot-sdd-coder__*` tools arrive; the worker says "The coder server is now connected, so
  I'll use the engine path" and runs `coder_begin_execution` → `coder_plan` → `coder_run_chunk` normally.

This time the model noticed the late tools by luck. The operator saw only the fallback warning and killed a healthy
worker mid-job, leaving a pool sub-worktree with uncommitted coder edits. Had the model not noticed, a whole feature
would have been built by the sequential loop (no seats, no fidelity gate, no engine evidence) while the engine was
fine. Requirement: the fallback may run only when it has been **verified** that parrot-sdd-coder does not connect
(or the engine itself requests it), and that must be enforced, not just written in the prompt.

## Root cause

- The step-0 rule of the Orchestrator Loop decides from the first-turn toolset:
  `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-worker.md:343` (same text in `.claude/agents/sdd-worker.md`
  and `.agents/agents/sdd-worker/agent.md:341`): "If either tool is unavailable, or the result is `status: error` with
  `error.code: roster_empty` … falling back to the sequential loop".
- Interactive Claude Code connects stdio MCP servers in the background and processes the initial prompt at once.
  The documented blocking-startup knobs (`MCP_CONNECTION_NONBLOCKING=0`, `CLAUDE_CODE_MCP_STARTUP_WAIT_MS`) apply to
  non-interactive / Agent SDK sessions only, and no hook input exposes a server's connection status (Claude Code docs:
  env-vars, mcp, hooks pages, read 2026-12-15).
- Nothing verifies reachability: `_launch` (`packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py:941`)
  runs a sandbox preflight (`:1017-1018`) but no MCP check. Nothing blocks the fallback path once the model chooses it.

## Research findings

- **Session MCP config.** In native mode MCP loading is Claude's own; the source is the primary checkout's `.mcp.json`
  (git-ignored), which `native_claude_sandbox.load_prefix_mcp_config(cwd)` reads safely
  (`packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1309`); `${VAR}` / `${VAR:-default}` expansion is
  `_expand_mcp_argument(value, environ)` (`:1198`). The entry today: `parrot-sdd-coder` →
  `<venv>/bin/parrot mcp-local sdd-coder --config <primary>/.parrot/mcp-toolkits.yaml`, `cwd` = primary checkout, `env` {}.
- **Env reaching the worker.** The tmux path forwards every `PARROT_SDD_*` variable plus `PATH`/`VIRTUAL_ENV`
  (`feature_launcher.py:887`, `_tmux_environment`); the foreground path passes `env` as `worker_env`. `MCP_TIMEOUT` is not
  forwarded today.
- **Engine-requested fallback already exists.** `coder_begin_execution` returns `fallback_required` / `fallback_reason`
  (`ExecutionPool.require_fallback`, `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/pool.py:264`; field at
  `sdd_coder/models.py:626`), and `coder_plan` raises `roster_empty` (`sdd_coder/engine.py:707`). Tool results arrive as an
  MCP text content item holding `{"status": "ok"|"error", "operation": …, "data": …, "error": {"code": …}}`.
- **Hook surfaces.** The worker frontmatter already has a PreToolUse guard (`_assets/claude/agents/sdd-worker.md:28-34`);
  the `hooks` CLI noun (`packages/ai-parrot/src/parrot/sdd/cli.py:342`) mounts hook verbs; the JSON deny shape and the
  stdin/stdout protocol to copy are in `packages/ai-parrot/src/parrot/sdd/scripts/dangerous_actions.py:426-429` and `main` (`:470`).
  The legacy shell-prefix policy allowlists every `command:` inside the agent's `hooks:` block
  (`native_claude_sandbox._agent_hook_commands`), PostToolUse included, so new frontmatter hooks need no policy change.
- **Per-session marks.** `.sdd-coder/` is git-ignored (`.gitignore:429`) and lives in the writable worktree.
- **Protected paths.** The native sandbox denies the worker writes to `.claude/agents/`, `native_claude_sandbox.py` and
  `worktree_environment.py` (`_denied_write_paths` / `_control_files`, `native_claude_sandbox.py:343`), and coder merges
  refuse `.claude/agents/` (`packages/ai-parrot/src/parrot/flows/dev_loop/protected_paths.py`). So the gate is a NEW module
  and verb (not an edit to `worktree_environment.py`), and the agent-definition change is a host step.
- **Installer.** Assets are rendered by replacing only the guard line (`packages/ai-parrot/src/parrot/sdd/installer.py:1081`,
  `_rendered_payload`); derived hook lines follow `dangerous_hook_command` (`installer.py:369-381`).
- **Tests that run `_launch`.** `packages/ai-parrot/tests/sdd/test_sdd_launch.py` (stubs `_preflight_sandbox`, `:20`) and
  `packages/ai-parrot/tests/sdd/test_sdd_launch_env.py` (calls `launcher.launch`). Prompt pins:
  `packages/ai-parrot/tests/flows/dev_loop/test_worker_prompt_orchestrator.py:190`.
- **Ledger.** Open issues on the touched files, out of scope: issue:0f4cefcec41d, issue:db95496da0a5, issue:4a3a57172fee,
  issue:a2b00f6415be.

## Decisions

1. Base branch `dev` (SDD tooling; ships with the next release).
2. When the launcher verifies parrot-sdd-coder unreachable, it still launches, prints the reason, and the fallback is
   allowed (it was verified).
3. When the preflight says `reachable` but the tools never reach the session, the worker waits at most 2 minutes and then
   STOPS and reports. It never falls back.
4. The worker builds tasks 1–3. The protected agent-definition change is applied from a host session after the worker
   finishes; its task file and index entry (HOTFIX-worker-coder-fallback-gate-4) are added then, so the worker never
   attempts a protected path.
5. The gate is a separate PreToolUse hook (`parrot sdd hooks coder-gate`), not an edit to `worktree_environment.py`.
6. Frontmatter commands for the new hooks end in `|| true`. The gate denies through JSON on exit 0, so a venv without the
   verb fails open only where the gate would be inactive anyway (an old launcher sets no `PARROT_SDD_CODER_PREFLIGHT`).
   Inside the module, an evaluation error while the gate is active denies (fail-closed).
7. `MCP_TIMEOUT` defaults to `90000` (ms) for the worker when unset; Claude's own default is 30 s.

## Fix plan

1. **HOTFIX-worker-coder-fallback-gate-1** — `coder_preflight.py`: host-side MCP stdio handshake (`initialize` +
   `tools/list`) against the `parrot-sdd-coder` entry of the primary `.mcp.json`; `parrot sdd coder preflight [--json]`.
2. **HOTFIX-worker-coder-fallback-gate-2** — `_launch` runs the preflight, prints it, exports
   `PARROT_SDD_CODER_PREFLIGHT=reachable|unreachable:<reason>` and a default `MCP_TIMEOUT` into the worker env (tmux and
   foreground). Depends on 1.
3. **HOTFIX-worker-coder-fallback-gate-3** — `coder_fallback_gate.py`: `gate` (PreToolUse) and `mark` (PostToolUse) modes,
   `parrot sdd hooks coder-gate` / `coder-mark` verbs, and installer baking of both hook lines. Depends on 1.
4. **Host step, after the worker** (added then as HOTFIX-worker-coder-fallback-gate-4; host-applied, never by a worker):
   - `.claude/agents/sdd-worker.md` frontmatter: add the two hooks below; rewrite the step-0 availability rule (text below);
     reword the description sentence and the "## Fallback: Sequential Loop (no parrot-sdd-coder server)" heading to
     "(verified unreachable, or requested by the engine)". Same prose in `.agents/agents/sdd-worker/agent.md` (no hooks there).
   - `python scripts/sdd/check_asset_sync.py --write` to regenerate `_assets/` and `manifest.json`.
   - Add `coder_fallback_gate.py` and `coder_preflight.py` to the `_control_files` names (`native_claude_sandbox.py:343`).
   - Update the prompt pins in `test_worker_prompt_orchestrator.py` (keep `roster_empty`; add `PARROT_SDD_CODER_PREFLIGHT`,
     `fallback_required`, the STOP rule).
   - Live checks: a CLI hook probe (scratch repo, `claude -p --agent` with a PostToolUse hook on an MCP tool) proves the
     frontmatter PostToolUse hook fires for MCP tools; then relaunch FEAT-996 with the new launcher and confirm the
     preflight line, `printenv PARROT_SDD_CODER_PREFLIGHT` = `reachable` inside the worker, and no fallback warning.

   Frontmatter hooks (exact):

   ```yaml
   hooks:
     PreToolUse:
       - matcher: "Bash|Write|Edit|MultiEdit|NotebookEdit"
         hooks:
           - type: command
             command: 'parrot sdd worktree guard --hook || exit 2'
             timeout: 10
           - type: command
             command: 'parrot sdd hooks coder-gate --hook || true'
             timeout: 10
     PostToolUse:
       - matcher: "mcp__parrot-sdd-coder__coder_begin_execution|mcp__parrot-sdd-coder__coder_plan"
         hooks:
           - type: command
             command: 'parrot sdd hooks coder-mark --hook || true'
             timeout: 10
   ```

   Step-0 rule (replaces "If either tool is unavailable … run "## Fallback: Sequential Loop"."):

   > **Availability is verified, never inferred from your toolset.** MCP servers connect asynchronously, so a
   > `mcp__parrot-sdd-coder__*` tool missing from your first turns is NOT unavailable. Before step 0, run
   > `printenv PARROT_SDD_CODER_PREFLIGHT` (the launcher's host-side MCP handshake):
   > - `reachable` → NEVER run the Fallback loop. If the tools are not in your toolset yet, wait: one Bash call
   >   `sleep 15`, then check again, at most 8 times (2 minutes). If they still have not arrived, STOP and report
   >   `parrot-sdd-coder verified reachable at launch, but its tools never reached this session`. The `coder-gate` hook
   >   enforces this: until `coder_begin_execution` succeeds it refuses edits outside `sdd/`, `parrot sdd task close` and
   >   `parrot sdd lint apply`.
   > - `unreachable:<reason>` → print `⚠️ parrot-sdd-coder unreachable (<reason>, verified at launch) — falling back to the
   >   sequential loop` and run "## Fallback: Sequential Loop".
   > - empty (a session not started by `parrot sdd launch worker`) → run `parrot sdd coder preflight --json` once.
   >   `"reachable": true` → follow the `reachable` rule; `"reachable": false` → fall back as for `unreachable`, quoting
   >   its `reason`. If the command is missing or errors, wait as for `reachable` and STOP if the tools never arrive.
   >
   > The engine may still request the fallback: `coder_begin_execution` returning `fallback_required: true` (print its
   > `fallback_reason`) or `coder_plan` returning `status: error` with `error.code: roster_empty` → print
   > `⚠️ parrot-sdd-coder requested fallback (<reason>) — falling back to the sequential loop` and run the Fallback loop.
   > A transport error on a parrot-sdd-coder call after the preflight said `reachable` is a STOP condition, not a fallback.

**Limitation.** The enforcement covers workers started by `parrot sdd launch worker` (Claude host). Hand-started sessions
get the prompt rule plus the in-session `parrot sdd coder preflight`; the agy (google host) worker gets the env var and
the prompt rule, but no gate hook.

## Validation commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_preflight.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_launch_env.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_coder_fallback_gate.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_installer_coder_gate.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py -q`
