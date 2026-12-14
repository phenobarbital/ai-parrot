# HOTFIX-native-sandbox-shell-prefix-3: live interactive qualification, coder guidance, wiki

**Feature**: native-sandbox-shell-prefix — stop the native sandbox hook from rewriting Bash calls under auto mode
**Spec**: `sdd/briefs/native-sandbox-shell-prefix.brief.md`
**Status**: done
**Priority**: medium
**Estimated effort**: M (2-4h)
**Depends-on**: HOTFIX-native-sandbox-shell-prefix-2
**Assigned-to**: unassigned

---

## Context

Headless runs do not reproduce the refusal, so the fix is only proven in an interactive auto-mode session.

## Scope

- Run an interactive `claude --permission-mode auto` session in a throwaway repository, with and without the native
  prefix, in which an `sdd-coder` subagent runs sub-worktree commands. Count refusals from the transcripts. Record the
  CLI version, the argument shapes and the counts in `prefix-qualification.md`. If the baseline run is not refused
  either, record that; do not claim the fix is proven live.
- `.claude/agents/sdd-coder.md`: add the resend rule that `sdd-worker.md:59` already has, then sync the packaged copy.
- `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md`: describe the native prefix and the remaining rewrites, and
  remove the statement that native sessions do not use the prefix.

**NOT in scope**: FEAT-927; changing `permissionMode`.

## Files to Create / Modify

| File | Action | Description |
|---|---|---|
| `sdd/state/BRIEF-native-sandbox-shell-prefix/prefix-qualification.md` | CREATE | probe shapes and live result |
| `.claude/agents/sdd-coder.md` | MODIFY | resend rule |
| `packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md` | MODIFY | packaged copy |
| `wiki/sdd-tooling/dev_loop/claude-native-sandbox.md` | MODIFY | native prefix section |

## Codebase Contract (Anti-Hallucination)

- `.claude/agents/sdd-worker.md:59` — the resend rule to mirror
- `.claude/agents/sdd-coder.md:49` — "In a native session, start every Bash command with …"
- `python scripts/sdd/check_asset_sync.py --write` / `--check` — packaged copies
- `.agents/agents/sdd-coder/agent.md` carries no native-session guidance, so it needs no change

## Complexity Contract

```json
{
  "schema_version": 1,
  "targets": [
    {
      "path": "sdd/state/BRIEF-native-sandbox-shell-prefix/prefix-qualification.md",
      "action": "CREATE"
    },
    {
      "path": ".claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": "packages/ai-parrot/src/parrot/sdd/_assets/claude/agents/sdd-coder.md",
      "action": "MODIFY"
    },
    {
      "path": "wiki/sdd-tooling/dev_loop/claude-native-sandbox.md",
      "action": "MODIFY"
    }
  ],
  "contract_symbols": []
}
```

## Acceptance Criteria

- [ ] The qualification file states the CLI version and the refusal count of both runs.
- [ ] `sdd-coder.md` and its packaged copy carry the resend rule; `check_asset_sync.py --check` passes.
- [ ] The wiki page matches the shipped behaviour.

## Validation Commands

- `PYTHONPATH=packages/ai-parrot/src pytest packages/ai-parrot/tests/flows/dev_loop/test_subagent_parity.py -q`

## Agent Instructions

Read the brief first. Touch only the listed files. Work from a host session: these files are write-protected inside
the worker sandbox.

## Completion Note

Run from a host session (Opus 5.5) on Claude Code 2.1.347, interactive auto mode, with a haiku `sdd-coder` subagent.
Baseline: both counted calls refused. With the prefix: 0 of 5 ordinary calls refused, heredoc and pipe included, and
imports resolved to the sub-worktree. All 3 calls with an explicit `timeout` were refused once, as designed; in the run
where the coder could resend, both resends ran. Details: `sdd/state/BRIEF-native-sandbox-shell-prefix/prefix-qualification.md`.
Validation: 467 passed over the five suites of the brief. The wider doc-contract suites gave 251 passed and 1 failed:
`test_worker_notification_protocol_order`, which also fails on `origin/dev` @ cf9eab6789 and has an open ledger issue.
