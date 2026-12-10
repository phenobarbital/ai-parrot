---
name: second-opinion
description: Get an adversarial second opinion from the external `codex` CLI — code reviews (uncommitted, vs a base branch, or a commit), design opinions, brainstorming, research cross-checks, follow-ups, and image mockups/wireframes. Use when asked for a second opinion, an external/adversarial review, or a codex cross-check.
---

# Second opinion with `codex`

Use this skill only when `reviewer` in `sdd/config.json` is `codex`; the reviewer rules
in `sdd/WORKFLOW.md` apply. In short: give the reviewer only the diff,
the requirement and the question (never your reasoning or preferred
conclusion); triage every substantive finding as `CONFIRM` / `REJECT` (with
reason) / `ESCALATE`; run each call as a background session; spot-check any
evidence it claims (test runs, files, symbols) before believing it.

With no external reviewer (or when `reviewer` is not `codex`), say so and use a Claude
subagent instead.

## Detection

```bash
if command -v codex &>/dev/null; then REVIEWER="codex"
else echo "No external reviewer CLI found"; fi
```

## codex commands

### Sandboxed SDD workers

When `PARROT_SDD_CODEX_REVIEW` is set, use the protected reviewer for adversarial code
reviews. First read its value, then issue **one literal absolute command** using that
path (replace `/absolute/launcher/path/review` below). Do not invoke it through an
environment-variable expansion, `env`, `bash -c`, `cd`, redirection, a pipe, or a
compound shell command. Set the Bash tool's `run_in_background` flag instead of `&`.

Write a neutral brief inside the launched feature worktree, then call:

```bash
/absolute/launcher/path/review --brief /absolute/worktree/review-brief.md --base <base_branch>
# Alternatives: --commit <revision> or --uncommitted, exactly one target.
```

The launcher binds the wrapper to that worktree; it accepts no extra Codex flags.
It runs outside Claude's sandbox with Codex's own read-only sandbox and no approval
escalation. Authentication uses the existing host Codex home. User/project tool
configuration, hooks, plugins and apps are not inherited. The wrapper reports the
private evidence directory containing `review.txt`, `session.log` and `result.json`;
check `review_status=completed`, the actual exit code and recorded HEAD before treating the review as complete.
Copy the report into the normal review artifact if needed. A nonzero exit means no
completed external review. A structured `blocked` report also makes the wrapper fail,
even when the Codex CLI exits zero. Do not retry by weakening sandbox settings.

This exception requires primary-checkout `[tool.parrot.sdd] sandbox_codex_review = true`
and a newly launched native-sandbox worker. It is unavailable in legacy/off/degraded
launches. If absent or failed, report the limitation explicitly.

### Host sessions

The following direct commands are for sessions where the protected worker wrapper
is not required. The worker exception does not cover brainstorming, resume or image generation.

```bash
# Reviews
codex exec review --uncommitted
codex exec review --base <base_branch>
codex exec review --commit <sha>

# Opinions, brainstorming, and cross-checks
codex exec --sandbox read-only -o <scratch-file> "<neutral brief>"

# Follow-up in the same Codex session
codex exec resume --last "<question>"

# Image generation / mockups / wireframes (codex-only)
codex exec --sandbox workspace-write -o <out.txt> \
  "Generate an image: <description>. Save as <name>.png"
```

Design research at spec time (FEAT-545) uses the same seat with its own
model and flags — see `/sdd-spec` §3b; do not improvise it from here.
