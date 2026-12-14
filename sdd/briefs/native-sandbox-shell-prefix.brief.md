---
kind: brief
slug: native-sandbox-shell-prefix
key: native-sandbox-shell-prefix
base_branch: dev
source:
  type: text
  ref: "operator report 2026-12-14: native sdd-coder seat of tool-source-documents HOTFIX-3 refused on every Bash call under auto mode"
  url: null
jira_issue_key: null
ledger_issue: null
ledger_issues: []
claim_actor: null
created: "2026-12-14"
---

# Brief: Stop the native sandbox hook from rewriting Bash calls under auto mode

<!-- FEAT-698. One brief = one fix. Task files live in sdd/briefs/<slug>/tasks/. -->

## Problem

The native `sdd-coder` seat for `HOTFIX-tool-source-documents-3` ended with no changes. Auto mode refused its
Bash calls:

> The server-side auto mode classifier gave no verdict for Bash: a hook changed this call's input after auto
> mode reviewed it, so the review does not cover what would run.

The refusal asks for the rewritten command back verbatim. That command was over 10,000 characters long (a
201-character command replayed through the hook comes out at 10,591). The coder resent its own command instead,
was refused again, and stopped. The session transcripts since 2026-12-01 show the same refusals in every native
`sdd-coder` run checked, on Claude Code 2.1.346 and 2.1.347; three FEAT-1021 attempts ended empty because of it.
The worker and `code-reviewer` seats are refused too, on ~1,000-character commands that RTK rewrote.

## Root cause

Auto mode reviews a Bash call before PreToolUse hooks run, so any `updatedInput` voids the review once.
`_wrap_bash` (`packages/ai-parrot/src/parrot/sdd/scripts/worktree_environment.py:863`) rewrites in two cases that a native session hits all the time:

1. **A sub-worktree task cwd.** A coder works in `<feature>--pool/<task>`, so its `PYTHONPATH` differs from the
   session's. The `claude-native` branch emits the difference as a literal list of every `packages/*/src`
   (`worktree_environment.py:908`): the sub-worktree's roots followed by the inherited session roots, ~10 KB. The
   `auto` backend already has a short form for exactly this, `derived_pythonpath_assignment` (`:524`), which the
   `claude-native` branch never adopted.
2. **RTK** (`:891`), for every command it can compact.

Both belong below the review, in `CLAUDE_CODE_SHELL_PREFIX`, as legacy mode already does. Native launches leave it
off: `_NATIVE_PREFIX_RTK_QUALIFIED = False` (`packages/ai-parrot/src/parrot/sdd/scripts/native_claude_sandbox.py:1431`), because the 2.1.321 probe saw no prefix invocation
under the native sandbox. That is no longer true.

A third cause made the refusals fatal: `.claude/agents/sdd-worker.md:59` tells the worker to resend the hook's
command verbatim, but `.claude/agents/sdd-coder.md` has no such instruction.

## Research findings

- **The prefix runs under the native sandbox on Claude Code 2.1.347** (live probe, throwaway repository): one
  argument, `SANDBOX_RUNTIME=1` and a single-uid `uid_map`, so it runs *inside* the sandbox. It also receives
  background calls, calls with an explicit `timeout`, and `Monitor` commands.
- **The argument has two shapes.** `_EVAL_PAYLOAD` (`packages/ai-parrot/src/parrot/sdd/scripts/shell_prefix.py:33`) only knows the first, so a heredoc or
  stdin-redirect command is not recognised today:

  | Command | Tail of the prefix argument | Matched today |
  |---|---|---|
  | plain, pipe, loop, multi-line, quotes, background, `timeout`, Monitor | `&& eval '<cmd>' < /dev/null && pwd -P >\| <file>` | yes |
  | heredoc (`<<`), stdin redirect (`< file`), heredoc piped | `&& eval '<cmd>' && pwd -P >\| <file>` | **no** |

  A prefix that sets the environment must parse both, or a coder's `git commit`/`python` heredoc would silently run
  with the session worktree's imports.
- **The refusal needs an interactive session.** Headless `claude -p --permission-mode auto` on 2.1.347 ran the
  rewritten calls without refusing them, so live qualification has to be interactive.
- **Disabled-branch defects.** With the flag on, `launch_worker` would pass `mode="required"` to
  `prepare_shell_prefix` (`native_claude_sandbox.py:1556`), which `load_policy` rejects (it accepts only `legacy` or
  `native`). It would also switch native sessions to the strict MCP snapshot, which only legacy needs, and would
  refuse to launch on an older CLI although the prefix is no boundary in native mode.
- **The coder's frontmatter hook gets no token.** `.claude/agents/sdd-coder.md:21` declares
  `parrot sdd worktree guard --hook || exit 2`, but the pass-through list is built from `sdd-worker.md` only
  (`native_claude_sandbox.py:1377`). Both files use the same command string today, so this works by coincidence.
- **Prior art.** Brief `legacy-sandbox-shell-prefix` built the prefix; `sdd-native-sandbox-default` moved the
  session-fixed variables into the launcher environment.
- **Related, not included.** FEAT-927 `agy-scoped-pythonpath` (approved, no tasks) covers the AGY hook and excludes
  Claude's. `issue:32af43882efd` (minor, open) is about write protection of the hook's lazy imports.
- No live branch touches these files.

## Decisions

1. **Scope (Q&A):** shorten the rewrite, then enable the prefix in native mode, so an ordinary command is not
   rewritten at all.
2. **FEAT-927 stays separate (Q&A).** The AGY functions are not touched.
3. **Base `dev` (Q&A)**, like the earlier sandbox briefs.
4. **Implemented from a host session (Q&A, `--inline`):** the files are write-protected inside the worker sandbox
   and live qualification needs the host.

Settled by research, not asked:

- In native mode the prefix is an optimisation, not a boundary. If it cannot be prepared (older CLI, unsafe state
  root) the launcher warns and starts without it; legacy still refuses.
- Native sessions keep their current MCP loading: no snapshot, no `--strict-mcp-config`.
- A call with an explicit `timeout`/`run_in_background` is still rewritten (the in-sandbox backstop), and so is one
  the test-scope guard changes. Those rewrites become short, and the coder is told how to resend them.
- An unrecognised preamble runs unchanged with a stderr warning. Failing closed would block every Bash call after a
  Claude Code update; staying silent would hide wrong imports.
- The native prefix requires Claude Code >= 2.1.347, the version probed.

## Fix plan

- **HOTFIX-native-sandbox-shell-prefix-1** — the `claude-native` rewrite uses `derived_pythonpath_assignment`.
- **HOTFIX-native-sandbox-shell-prefix-2** — the prefix sets the task worktree's environment in native mode, the launcher enables it, and
  the hook stops rewriting ordinary commands. Depends on 1.
- **HOTFIX-native-sandbox-shell-prefix-3** — live interactive qualification, coder guidance and wiki page. Depends on 2.

## Validation commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_worktree_environment.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_shell_prefix.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_native_claude_sandbox.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/sdd/test_sdd_launch.py -q`
- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_subagent_parity.py -q`
