---
title: Private SDD research
summary: Choose where to keep evidence and check public SDD changes before publication.
---

# Private SDD research

## Purpose

Keep enough evidence to resume a run after its worktree disappears. Put the technical
conclusion and sanitized supporting facts directly in the proposal, spec or task.
A reader with a fresh clone must be able to act without opening a private file.
Leave out customer names, email addresses and data rows.

| What you need | Where it lives | Who cleans it |
|---|---|---|
| Proposal checkpoint and findings | Primary checkout’s `.parrot/research/<FEAT-ID>/` | Operator |
| Intake, design and brief drafts | Separate run directories in `.intake/`, `.design_research/` and `.brief/` under that research root | The daily hook prunes only stale direct intake children after 10 days. Operators clean the rest. |
| A disposable dump or discarded draft | Current checkout’s `artifacts/private/<run-id>/` | Operator or worktree removal |

Resume a proposal with `/sdd-proposal --resume FEAT-123`. The command reads the shared
`FEAT-123/state.json`. Keep handoff and audit evidence there from the start. Never put
private inputs in logs, commits or CI uploads. Git ignores these locations but provides
no encryption or access control.

Each expert consultation gets its own run. Triage only the returned files. When a feature
ID becomes available, move just that run from `.contributions/<doc-slug>/<run-id>/` to
`<FEAT-ID>/contributions/<run-id>/` under the same research root. Skip empty, failed
and already scoped runs. Use a no-replace move. On collision or error, warn and leave
both sides intact for inspection.

## Public API

- [PrivacyFinding, forbidden_paths, load_terms and scan_lines](ref:parrot.sdd.scripts.check_sdd_privacy)

## Configuration & Parameters

Install hooks once per clone. Keep the local list in the primary checkout’s ignored
`.parrot/private-terms.txt`. Use one literal term per line, at least three characters
after trimming. Blank lines and lines beginning with `#` are ignored. Matching is
case-insensitive in running text and excludes identifiers and paths.

`SDD_PRIVATE_TERMS` overrides the file even when empty. Set the GitHub Actions
repository secret of that name to the same multiline list. CI passes it through the
environment. When it is empty, including on fork pull requests, only term matching
is skipped. Never put the list on a command line.

The guard rejects private paths anywhere in the Git change set, including forced adds,
binary files and rename destinations. Under `sdd/state/`, only `jira-auto/` and
`jira-auto-deferred/` are eligible for publication. Content checks still apply.

Added lines under `sdd/` are checked for private terms, email addresses and credential
values loaded from the primary checkout’s `env/` when available. Generated exports in
`sdd/ledger/` and `sdd/experience/` skip email checks and warn on terms. Credentials
still block. Use synthetic addresses under `example.com`, `example.net`, `example.org`
or their subdomains, `localhost`, or domains ending in `.example`, `.test`, `.invalid`
or `.localhost`. The guard also permits Git transport users, GitHub’s
`users.noreply.github.com` and Anthropic’s noreply address.

## Usage Examples

Install the hooks, check the index before committing and check the whole branch before pushing.

```bash
parrot sdd hooks install
parrot sdd closeout check-privacy --staged
parrot sdd closeout check-privacy --base origin/dev
```

To remove the managed hooks, run `parrot sdd hooks install --uninstall`.

## Gotchas

Exit code **0** means clean or warnings only. **1** means a blocking finding.
**2** means incomplete inspection or invalid configuration. Fix the configuration
or restore the missing Git history and rerun before publishing. Reports identify the
path, line, kind and originating commit when available without printing matched text.

Git plumbing and skipped hooks can bypass local checks. The range check inspects
each commit and the final tracked paths. A later revert leaves the original leak in
history. Before pushing, remove it from every affected unpublished commit and recheck.

CI detects leaks after publication. Rotate any exposed credential immediately, remove
the sensitive content and notify the responsible operator privately. Coordinate any
rewrite of published history as a separate decision.

## Related

- [Expert consultation](expert-consult.md) explains how to triage individual findings.
