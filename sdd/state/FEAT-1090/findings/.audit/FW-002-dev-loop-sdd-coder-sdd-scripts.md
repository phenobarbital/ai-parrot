---
id: FW-002
query_id: Q002
type: wiki_query
intent: "Orient: how the dev-loop and sdd-coder use SDD worktree and sandbox scripts."
executed_at: 2026-12-27T13:52:35Z
duration_ms: 1922
parent_id: null
depth: 0
---

# FW-002 — dev-loop / sdd-coder and the SDD worktree and sandbox scripts

## Summary

The wiki documents the worker launch path as `parrot sdd launch worker`, which "runs `ensure_worktree`" and then launches; the host-side launcher is `parrot/flows/dev_loop/feature_launcher.py`, which the graph shows importing `native_claude_sandbox` and `worktree_environment` as siblings (`from . import ...`, with a bare-import fallback) and deferring `parrot.knowledge.wiki.experience.fastpath`. `worktree_environment.py` "builds the shared Bubblewrap runner used by all in-process dispatcher subprocesses"; a launch copies `shell_prefix.py`, `worktree_environment.py` and `native_claude_sandbox.py` read-only into a state directory and runs those copies. The sandbox lists `experience_hook.py`, `fastpath.py`, `transitions.py`, `launcher.py`, `version.py` and the `__init__.py` of every package they import through as OS-denied control files. The `sdd_coder/engine.py` top-level imports recorded by the graph contain no `parrot.sdd` import; the wiki text cross-references `parrot.sdd.scripts.lint_scope` from the orchestrator page.

## Citations

- path: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
  lines: 125-135
  symbol: "Launcher entry points"
  excerpt: |
    | Interactive worker | `parrot sdd launch worker <FEAT-ID\|slug> [--tmux] [--detach] ...` | Resolves the feature, runs `ensure_worktree`, prepares the upstream ..., then launches `run <FEAT-ID>`. |
    | Deprecated interactive alias | `scripts/sdd/launch_worker.sh ...` from inside the feature worktree | Prints a deprecation warning, then compiles policy for `$PWD` ... |
    | Dev-loop dispatcher (`ClaudeCodeDispatcher`, SDK-bundled CLI) | `ClaudeCodeDispatchProfile(subagent="sdd-worker" \| "sdd-coder", ...)` | compiled for the dispatch cwd; `PARROT_SDD_SANDBOX_BACKEND=claude-native` ... |

- path: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
  lines: 45-45
  symbol: "Hook delivery"
  excerpt: |
    PostToolUse and PostToolUseFailure hooks are advisory and use the isolated shared Python interpreter. Their
    runtime files (`experience_hook.py`, `fastpath.py`, `transitions.py`, `launcher.py`, `version.py`, and the
    `__init__.py` of every package those imports pass through) are protected as OS-denied control files.

- path: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
  lines: 273-277
  symbol: shell-prefix state directory
  excerpt: |
    The policy and executable live below `$XDG_STATE_HOME/parrot-sdd/shell-prefix/<session>/` ... The directory also
    holds read-only (0400) copies of `shell_prefix.py`, `worktree_environment.py` and `native_claude_sandbox.py`,
    ...; the executable runs those copies, so a launcher started from a feature worktree never executes prefix
    code the session could edit.

- path: `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`
  lines: 421-421
  symbol: `[tool.parrot.sdd]` launcher defaults
  excerpt: |
    - Launcher defaults live in `[tool.parrot.sdd]` of the **primary checkout's** `pyproject.toml`:

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 1304-1329
  symbol: "Shared environment protection"
  excerpt: |
    `worktree_environment.py` builds the shared Bubblewrap runner used by all
    in-process dispatcher subprocesses, including patch application. Native Claude
    `sdd-worker` and `sdd-coder` definitions wrap Bash via `PreToolUse`; programmatic
    Claude dispatch also injects these hooks because prompt loading strips YAML
    frontmatter.
    ...
    mounts; package-manager allowlists are only early feedback. Task package source
    directories are prepended to `PYTHONPATH` so tests exercise the task checkout.

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 657-667
  symbol: "Branches & worktrees"
  excerpt: |
    Each attempt gets its own branch and sub-worktree:
    `<feature_branch>--<TASK-NNN>-a<attempt>` under
    `<WORKTREE_BASE_PATH>/<feature_branch>--pool/<TASK-NNN>-a<attempt>/`.

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 1162-1162
  symbol: wiki ref to `parrot.sdd.scripts.lint_scope`
  excerpt: |
    - [Lint command](ref:parrot.sdd.scripts.lint_scope) — `parrot sdd lint

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 29-32
  symbol: sibling imports (wiki id `file:packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`; page content truncated)
  excerpt: |
        from . import native_claude_sandbox, worktree_environment
    ...
        import native_claude_sandbox
        import worktree_environment

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`
  lines: 351-352
  symbol: deferred experience import
  excerpt: |
            from parrot.knowledge.wiki.experience.fastpath import resolve_plane_dir
            from parrot.knowledge.wiki.experience.sync import sync_global

- path: `packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`
  lines: 52-95
  symbol: top-level imports (wiki id `file:packages/ai-parrot/src/parrot/flows/dev_loop/sdd_coder/engine.py`; page content truncated)
  excerpt: |
    from parrot import conf
    from parrot.clients.factory import LLMFactory
    from parrot.knowledge.wiki.experience.service import ExperienceService
    from parrot.flows.dev_loop.procs import git_env, run_bounded
    from parrot.flows.dev_loop.worktree_manager import (  # verified: worktree_manager.py:75, :41

- path: `packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py`
  lines: 1-1
  symbol: Q002 top hit (wiki id `file:packages/ai-parrot/tests/sdd/test_sdd_launch_coder_preflight.py`, score=1.00)
  excerpt: |
    """Tests for the launcher's coder preflight wiring (HOTFIX-worker-coder-fallback-gate-2)."""

- path: `sdd/briefs/worker-coder-fallback-gate/tasks/HOTFIX-worker-coder-fallback-gate-2-launcher-preflight.md`
  lines: 28-61
  symbol: brief task (wiki score=0.91)
  excerpt: |
    In `packages/ai-parrot/src/parrot/flows/dev_loop/feature_launcher.py`:
    1. Add `def _coder_preflight(worktree: Path, env: dict[str, str]) -> str`: import `coder_preflight` **inside the
    ...
    **NOT in scope**: `coder_preflight.py` itself (task 1), `native_claude_sandbox.py` (protected — do not edit it even if

- path: `scripts/sdd/launch_worker.sh`
  lines: n/a (named in wiki/sdd-tooling/dev_loop/claude-native-sandbox.md:130)
  symbol: deprecated interactive launcher alias
  excerpt: |
    | Deprecated interactive alias | `scripts/sdd/launch_worker.sh [--sandbox-allow-domain HOST]... [claude args]` ...

- path: `wiki/sdd-tooling/dev_loop/sdd-coder-orchestrator.md`
  lines: 20-51
  symbol: "Install" (MCP server registration)
  excerpt: |
    "parrot-sdd-coder": {
      "command": "/abs/path/to/repo/.venv/bin/parrot",
      "args": ["mcp-local", "sdd-coder",
               "--config", "/abs/path/to/repo/.parrot/mcp-toolkits.yaml"],
      "cwd": "/abs/path/to/repo"
    }

## Notes

- The graph shows `feature_launcher.py` importing `worktree_environment` as a dev_loop sibling, while `launcher.main_parrot` (FW-003) imports `parrot.sdd.scripts.worktree_environment`. The wiki does not say whether these are two modules or one re-exported; the tests for the launcher live under `packages/ai-parrot/tests/sdd/` although the launcher module is under `parrot/flows/dev_loop/`.
- The control-file rule ("the `__init__.py` of every package those imports pass through") is path-based: it is documented against the current location of `experience_hook.py` (see FW-003, FW-007).
- The Install section of the orchestrator page (lines 20-70) registers the MCP server as `<repo>/.venv/bin/parrot mcp-local sdd-coder --config .parrot/mcp-toolkits.yaml`; it names no distribution.
- Reverse dependency recorded by the graph (see FW-007): `parrot/sdd/scripts/finalize_task.py`, `review_checkpoint.py` and `check_task_graph.py` reference `parrot/flows/dev_loop/*` modules.
- [cross-lane: type=grep, intent=every "parrot.sdd" / "sdd.scripts" import or subprocess string inside packages/ai-parrot/src/parrot/flows/dev_loop/ (function-local imports and "-m parrot.sdd.scripts.X" command strings are not graph edges)]
- [cross-lane: type=glob, intent=does packages/ai-parrot/src/parrot/flows/dev_loop/worktree_environment.py exist next to parrot/sdd/scripts/worktree_environment.py, and which one holds the code]
