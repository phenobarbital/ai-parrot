# HOTFIX-worker-coder-fallback-gate-1: coder_preflight — host-side MCP handshake with parrot-sdd-coder

**Feature**: worker-coder-fallback-gate — sdd-worker falls back only after a verified parrot-sdd-coder failure
**Spec**: `sdd/briefs/worker-coder-fallback-gate.brief.md`
**Status**: pending
**Priority**: high
**Estimated effort**: M (2-4h)
**Depends-on**: none
**Assigned-to**: unassigned

---

## Context

The worker decides "parrot-sdd-coder unavailable" from its first-turn toolset, but MCP servers connect asynchronously
(brief, Root cause). Nothing verifies reachability. This task ships the verification: a real MCP stdio handshake
against the same server entry the worker session uses. Task 2 runs it in the launcher; task 3 reads its env value.

## Scope

Create `packages/ai-parrot/src/parrot/sdd/scripts/coder_preflight.py`, **stdlib + pydantic only at import time** (no
`parrot.*` import at module level; import `native_claude_sandbox` lazily inside the function that needs it, because
`feature_launcher`'s tmux child runs under `python -S` and must never import this module):

1. Constants: `SERVER_NAME = "parrot-sdd-coder"`, `REQUIRED_TOOLS = ("coder_begin_execution", "coder_plan")`,
   `PREFLIGHT_ENV = "PARROT_SDD_CODER_PREFLIGHT"`, `TIMEOUT_ENV = "PARROT_SDD_CODER_PREFLIGHT_TIMEOUT"`,
   `DEFAULT_TIMEOUT_S = 90.0`, `PROTOCOL_VERSION = "2025-06-18"`.
2. `class PreflightResult(BaseModel)` (frozen): `reachable: bool`, `reason: str = ""`, `tools: tuple[str, ...] = ()`,
   `elapsed_s: float = 0.0`, and `def env_value(self) -> str` → `"reachable"` or `f"unreachable:{reason}"` where the
   reason is single-line, stripped of control characters and capped at 200 characters.
3. `async def probe_server(server: Mapping[str, Any], *, environ: Mapping[str, str], cwd: Path, timeout_s: float)
   -> PreflightResult` — spawn `command` + `args` (each expanded with
   `native_claude_sandbox._expand_mcp_argument(value, environ)`), working directory = the entry's `cwd` (expanded) or
   `cwd`, environment = `environ` updated with the entry's `env` mapping (values expanded). Use
   `asyncio.create_subprocess_exec` with stdin/stdout pipes, stderr piped and drained concurrently into a bounded tail
   buffer, and `start_new_session=True`. Speak newline-delimited JSON-RPC 2.0:
   - send `initialize` (id 1, params `{"protocolVersion": PROTOCOL_VERSION, "capabilities": {}, "clientInfo":
     {"name": "parrot-sdd-preflight", "version": "1"}}`), wait for the response with id 1;
   - send the `notifications/initialized` notification;
   - send `tools/list` (id 2), follow `nextCursor` pages, collect tool names.
   Ignore stdout lines that are not JSON objects (startup banners) and messages without a matching id. The whole
   exchange is bounded by `timeout_s`. Always terminate the server afterwards: close stdin, wait up to 5 s, then
   SIGTERM the process group, wait up to 5 s, then SIGKILL it. Never leave a child behind.
   Reasons (exact prefixes, tests pin them): `not_configured` (no `parrot-sdd-coder` entry), `invalid_config:<detail>`,
   `spawn_failed:<OSError>`, `exited:<returncode>` (+ last stderr line when present), `timeout:<seconds>s`,
   `protocol:<detail>` (error response or malformed result), `missing_tools:<comma-separated names>`.
4. `def run_coder_preflight(worktree: Path, *, environ: Mapping[str, str] | None = None, timeout_s: float | None = None)
   -> PreflightResult` — read the document with `native_claude_sandbox.load_prefix_mcp_config(worktree)` (a
   `RuntimeError` from it → `invalid_config:<message>`), take `mcpServers[SERVER_NAME]`, resolve the timeout
   (argument, else `TIMEOUT_ENV`, else `DEFAULT_TIMEOUT_S`; a malformed value → default), run `probe_server` with
   `asyncio.run`, and log the outcome with `logging.getLogger(__name__)`. The primary checkout (for the default cwd)
   comes from `native_claude_sandbox._native_roots(worktree)[2]`, the same root `load_prefix_mcp_config` reads from.
5. `def main(argv: Sequence[str] | None = None) -> int` — argparse: `--worktree PATH` (default: cwd), `--json`,
   `--timeout SECONDS`. Prints `result.model_dump_json()` with `--json`, otherwise one line
   `parrot-sdd-coder preflight: <env_value> (<n> tools, <elapsed>s)`. Exit 0 when reachable, 3 when unreachable.
6. Mount it in `packages/ai-parrot/src/parrot/sdd/cli.py` `VERBS` as a new noun:
   `"coder": {"preflight": ("coder_preflight", (), "Verify parrot-sdd-coder answers an MCP handshake (initialize + tools/list).")}`.
7. Tests in `packages/ai-parrot/tests/sdd/test_coder_preflight.py` with a fake stdio MCP server written by the test to
   `tmp_path` (a small Python script run with `sys.executable`), and a fake primary checkout whose `.mcp.json` points at it.

**NOT in scope**: the launcher (task 2), the gate/mark hooks (task 3), any prompt or `.claude/` change (host step),
`native_claude_sandbox.py` edits (protected).

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `packages/ai-parrot/src/parrot/sdd/scripts/coder_preflight.py` | CREATE | Handshake probe, result model, CLI main |
| `packages/ai-parrot/src/parrot/sdd/cli.py` | MODIFY | Mount `parrot sdd coder preflight` |
| `packages/ai-parrot/tests/sdd/test_coder_preflight.py` | CREATE | Unit tests with a fake stdio MCP server |

## Codebase Contract (Anti-Hallucination)

### Verified Imports
```python
from parrot.sdd.scripts import native_claude_sandbox  # lazily, inside functions — packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py
```

### Existing Signatures to Use
```python
# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1309
def load_prefix_mcp_config(cwd: Path) -> dict[str, Any]:  # primary .mcp.json; {"mcpServers": {}} when absent/malformed; RuntimeError on symlink/non-regular
# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1198
def _expand_mcp_argument(value: str, environ: Mapping[str, str]) -> str:  # ${VAR} / ${VAR:-default}, single pass
# packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:250
def _native_roots(cwd: Path) -> tuple[Path, Path, Path]:  # [2] is the primary checkout root
# packages/ai-parrot/src/parrot/sdd/cli.py:342 — VERBS["hooks"] shows the (module, prefix_args, help) tuple shape;
# cli.py:428 mounts every noun of VERBS; tests/sdd/test_sdd_cli.py:289 asserts mounted_modules() == modules-with-main - _UNMOUNTED
```

### Does NOT Exist
- ~~`parrot.sdd.scripts.coder_preflight`~~ — this task creates it.
- ~~a `coder` noun in `VERBS`~~ — this task adds it.
- ~~an MCP client already used by `parrot.sdd`~~ — do not import the `mcp` SDK (it is not a core dependency); speak JSON-RPC directly.

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {"path": "packages/ai-parrot/src/parrot/sdd/scripts/coder_preflight.py", "action": "CREATE"},
    {"path": "packages/ai-parrot/src/parrot/sdd/cli.py", "action": "MODIFY"},
    {"path": "packages/ai-parrot/tests/sdd/test_coder_preflight.py", "action": "CREATE"}
  ],
  "contract_symbols": [
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#load_prefix_mcp_config",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#_expand_mcp_argument",
    "sym:packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py#_native_roots"
  ]
}
```

## Implementation Notes

- Read stdout with `asyncio.StreamReader.readline`; set a generous `limit` (tool lists can be long).
- The real server is `parrot mcp-local sdd-coder`: it imports parrot (several seconds) and `navconfig` may print to
  stdout before the protocol starts — hence "ignore non-JSON lines".
- Kill the process group (`os.killpg`) so grandchildren die too; guard against `ProcessLookupError`.
- No `print` in library code paths except `main`'s result line (CLI output); use the module logger elsewhere.
- Google-style docstrings, type hints, 120 columns.

## Acceptance Criteria

- [ ] Fake server that answers both requests with both required tools → `reachable=True`, `env_value() == "reachable"`.
- [ ] Missing entry → `not_configured`; server missing a required tool → `missing_tools:coder_plan`; server that exits
      at once → `exited:<rc>`; server that never answers → `timeout:<n>s` within the bound (use a ~1 s timeout in tests);
      nonexistent command → `spawn_failed:`; JSON-RPC error on `initialize` → `protocol:`.
- [ ] Banner lines on stdout before the first response are ignored.
- [ ] Paginated `tools/list` (`nextCursor`) is followed.
- [ ] No server process survives a probe (assert the fake server's pid is gone, including after a timeout).
- [ ] `${VAR}` in `command`/`args`/`env` is expanded from `environ`.
- [ ] `parrot sdd coder preflight --json` exits 0/3 and prints the model JSON; `test_sdd_cli.py` stays green.
- [ ] `env_value()` is one line, ≤ 200 chars after the prefix.

## Validation Commands

- `pytest packages/ai-parrot/tests/sdd/test_coder_preflight.py -q`
- `pytest packages/ai-parrot/tests/sdd/test_sdd_cli.py -q`

## Test Specification

```python
# packages/ai-parrot/tests/sdd/test_coder_preflight.py
from parrot.sdd.scripts import coder_preflight


def test_reachable_server(fake_primary):  # fixture: tmp primary checkout + .mcp.json + fake server script
    result = coder_preflight.run_coder_preflight(fake_primary.worktree, environ=fake_primary.env, timeout_s=10)
    assert result.reachable and set(coder_preflight.REQUIRED_TOOLS) <= set(result.tools)
    assert result.env_value() == "reachable"


def test_timeout_kills_server(fake_primary_silent):
    result = coder_preflight.run_coder_preflight(fake_primary_silent.worktree, environ=fake_primary_silent.env, timeout_s=1)
    assert not result.reachable and result.reason.startswith("timeout:")
    # assert the recorded pid no longer exists
```

## Agent Instructions

When you pick up this task: verify the Codebase Contract anchors first, implement only the listed files, run the
Validation Commands with `PYTHONPATH=packages/ai-parrot/src`, commit, then close the task.

## Completion Note

Implemented by seat kimi-k3 (nova, us.moonshotai.kimi-k3), 1 attempt, 0 retries. Added coder_preflight.py (+tests, CLI `coder` noun). Merge-tier validation green; only baseline red: test_sdd_cli_mounts_every_helper (codex_review, pre-existing). Review: no fixes needed (review_ref coder-review:f90a7293e9fbffe83bb144a7).
