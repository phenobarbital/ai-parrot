# Native shell prefix: live qualification

- Date: 2026-12-14
- Claude Code: 2.1.347, interactive, `--permission-mode auto`, `--setting-sources project,local`
- Main session: sonnet. Commands run by an `sdd-coder` subagent (haiku, its frontmatter model).
- Sandbox: native, with the settings `native_sandbox_settings` compiles for the worktree.
- Harness: a script that builds the same settings, environment and prefix as `launch_worker` and then starts `claude`.
  It does not go through `parrot sdd launch worker`. MCP servers were disabled in the interactive runs.
- Counts come from the subagent transcripts: a result with "a hook changed this call's input" is a refusal.

## Interactive runs

Every command starts with `cd <sub-worktree> && …`.

| Run | Code | Calls | Refused |
|---|---|---:|---:|
| Baseline | `origin/dev` @ cf9eab6789, no prefix | 2 counted | 2 |
| Prefix, no `timeout` | this branch | 4 | 0 |
| Prefix, explicit `timeout` | this branch | 1 | 1 |
| Prefix, explicit `timeout`, coder told to resend | this branch | 2 | 2, then both resends ran |
| Prefix, no `timeout`, same session | this branch | 1 | 0 |

- The baseline run was read after its first two calls, both refused; the remaining three were not counted.
- The four unrefused calls were a `python3 -c` import, a pipe, a heredoc that imports `parrot`, and two chained `git`
  commands. Both imports resolved to the **sub-worktree**, so the prefix set `PYTHONPATH` for the plain and the
  heredoc form.
- A refusal message was 9,322–9,353 characters in the baseline and 1,360–1,413 with the short rewrite.
- A call with an explicit `timeout` is still rewritten by design. With the resend rule in `sdd-coder.md`, the coder
  resent the quoted input once per call and both ran.

## After the review fixes

The same two probes, with the corrected code:

| Run | Calls | Refused |
|---|---:|---:|
| No `timeout` (two runs of four, one extra call) | 9 | 0 |
| Explicit `timeout` (four calls) | 4 | 4, then all four resends ran, with RTK applied where it has a rewrite |

One of the nine, the heredoc, failed with `bwrap: Can't get type of source …/flows/dev_loop/codex_review.py` while two
probe sessions ran at once in the same worktree. The same call passed when the session ran alone. That path is not in
the repository; it looks like a placeholder of Claude's sandbox that the other session removed. Not investigated
further.

**MCP servers.** Headless, with and without the prefix: `wikitoolkit`, `parrot-sdd-coder`, `parrot-bounded-source` and a
probe server all connected, a `wiki_status` call answered, and the probe server received its arguments intact
(`two words`, `it's;a$HOME&&b`, `*` and an empty string).

## Argument shapes (2.1.347, logging prefix in a throwaway repository)

The prefix gets one argument, with `SANDBOX_RUNTIME=1` and a single-uid `uid_map`: it runs inside the native sandbox.

| Command | Tail of the argument |
|---|---|
| plain, pipe, loop, multi-line, quotes, background, `timeout`, `Monitor` | `&& eval '<cmd>' < /dev/null && pwd -P >\| <file>` |
| heredoc, stdin redirect, heredoc piped | `&& eval '<cmd>' && pwd -P >\| <file>` |

## Limits

- Headless `claude -p --permission-mode auto` did not refuse rewritten calls on 2.1.347, so it cannot qualify this fix.
- The samples are small: they show the mechanism, not a refusal rate over a full feature run.
- This supersedes `sdd/state/BRIEF-legacy-sandbox-shell-prefix/prefix-native-probe.md` (2.1.321, no prefix invocation).
