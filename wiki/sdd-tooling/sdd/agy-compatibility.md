---
title: SDD on Google Antigravity (agy)
summary: How the SDD workflow, its hook guard and its sub-agents run under the agy CLI, attended and unattended.
---

# SDD on Google Antigravity (agy)

## Purpose

The SDD workflow runs fully on Google Antigravity CLI (`agy`) with both interactive and unattended modes. It uses the `parrot-sdd-permissions` hook for command validation, worktree environment protection, and file containment. The workflow supports all SDD operations including task decomposition, implementation, code review, and PR management through specialized sub-agents. See the Antigravity Adaptation Contract (`docs/sdd/AGY.md`) for detailed runtime adaptations.

## Public API

- `agy_verdict` — worktree-environment guard and file containment for one AGY event
- `evaluate` — the `parrot-sdd-permissions` hook decision (deny > force_ask > ask, unattended mapping)
- `launch_agy_worker` — the unattended worker launch
- `launch_session` — interactive brief/fix sessions
- `GoogleCodingDispatchProfile` — dispatcher seat profile

## Configuration & Parameters

- `parrot sdd install --host google` — installs the hook with matcher `run_command|write_file|edit_file`, allow-rules, and `--no-agy-permissions` to skip managed hook installation
- `parrot sdd launch worker|brief|fix --host google` — launches with Google Antigravity CLI; `PARROT_SDD_HOST=google` is the environment equivalent
- `PARROT_SDD_AGY_UNATTENDED=1` — enables unattended mode where `force_ask` becomes `deny` 
- `PARROT_SDD_SANDBOX_BACKEND=bubblewrap` — enables Bubblewrap sandboxing for unattended workers
- `GoogleCodingDispatchProfile` supports `mode` values `"accept-edits"`, `"auto"`, `"plan"` and `effort` values `"low"`, `"medium"`, `"high"`, `"xhigh"`, `"max"`

## Usage Examples

Install SDD for Google Antigravity:
```bash
parrot sdd install --host google
```

Official AGY installation (required, snap is unsupported):
```bash
curl -fsSL https://antigravity.google/cli/install.sh | bash
```

Launch unattended worker:
```bash
parrot sdd launch worker --host google FEAT-123
```

Launch interactive session:
```bash
parrot sdd launch brief --host google ISSUE-456
```

Expected refusals include:
- Community snap installations (unsupported)
- Commands that modify shared environments
- File operations outside the checkout boundary
- Unapproved risky commands in interactive mode

## Delegated briefs and fixes

The agy `/sdd-brief` and `/sdd-fix` twins hand the implementation to a detached agy worker, the way the Claude
twins hand it to a Claude worker:

```bash
parrot sdd launch worker <KEY> --host google --tmux --detach
```

`<KEY>` is the brief key, or `FEAT-<NNN>` for an SDD-lane fix group. The session prints the tmux session name and
ends. When the worker is done, run `/sdd-done <KEY>`, or `/sdd-done FEAT-<NNN>` for an SDD-lane group, which
closes issues from its verified tasks.

For a brief, the Brief Lane opens the PR. Before the push it checks each id in `ledger_issues`: ids that fail the
check are unclaimed. A PR-only finish closes nothing and prints one `wikitoolkit ledger close` command per
remaining id, with the recorded `claim_actor`, to run after the merge. Only a confirmed `--merge` into a dev-based
brief runs those commands itself.

The agy `/sdd-done` twin is derived from the Claude command: only the frontmatter, the closeout-hook subagent
line and the background-command note differ, and `tests/sdd_scripts/test_sdd_done_brief_contract.py` fails when they drift (FEAT-991).

**Network domains fall back to a Claude worker.** `--host google` is refused when `sandbox_allowed_domains` is set in
the primary checkout's `pyproject.toml`, because the Bubblewrap wrapper does not isolate the network. The agy twins
then run the same command once without `--host google`: a Claude worker, whose sandbox enforces the domains, builds
the work. The AI-Parrot repository sets the domains, so delegated work launched from agy there runs on Claude. The
configured domains are never removed to get an agy worker.

A launch also fails when the snap `agy` is installed, Bubblewrap is missing, or `parrot sdd install --host google`
was not run. In every failed launch the brief and the ledger claim stay in place, and the session prints the
command and reports `launch pending`.

## Gotchas

- Hook `allow` approves nothing; permission rules in `~/.gemini/antigravity-cli/settings.json` control actual approvals
- `force_ask` runs under `--dangerously-skip-permissions` (hence the unattended mapping to `deny`)
- Only the launcher's worker (`parrot sdd launch worker --host google`) is a supported unattended mode
- `--mode auto` is account-gated and may silently fall back to default mode
- The community snap is refused (official install command required)
- Fresh shell per `run_command` means `cd` and environment variables don't persist across calls
- Self-updating `agy` — re-run probes after hook/permission changes

## Related

- [Antigravity notes](ANTIGRAVITY.md) — earlier agy integration notes
- Antigravity Adaptation Contract (`docs/sdd/AGY.md`) — runtime adaptations for Google Antigravity CLI
- [AGY Permission Hook](../../../.agents/hooks.json) — the managed permission hook configuration