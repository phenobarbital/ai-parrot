---
id: F010
query_id: "Q023"
type: git_log
intent: "Prior attempt at a ledger→Jira / external-tracker sync; concurrent ledger work."
executed_at: 2026-12-07T20:23:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FG-004]
---

# F010 — No prior ledger→Jira sync, and no unmerged ledger branch in flight

## Summary

`git log origin/dev -i --grep=ledger --grep=jira --all-match` returns 12 commits. None is a ledger→Jira or ledger→external-tracker sync: they match only because their bodies mention both words incidentally (credential docs, reviewer ticket-id resolution, test hygiene). The only on-topic hit is this feature's own FEAT-986 reservation (7c7f93f132). Of the remote branches not merged into origin/dev, none touches the ledger. The three Jira-named ones are old OAuth/crew branches (`feat-107-jira-oauth2-3lo`, `feat-144-cross-repository-jiratoolkit-oauth2-3lo`, `jira-crew`). The design starts greenfield, with no concurrent ledger feature branch to conflict with.

## Citations

- excerpt: |
    7c7f93f132 2026-12-07 sdd: reserve 1 feature id(s) for wikitoolkit-ledger-sync-jira
    f34ad250f8 2026-10-23 docs(services-vault-token-sync-tech-debt): TASK-4672 — write the Jira credential ownership down
    16f633264f 2026-10-29 fix(github-reviewer): resolve the ticket / feature id from the branch and title, never the PR body
    769ca85168 2026-10-17 sdd: ledger snapshot for FEAT-696 — jiratoolkit-upgrades

- excerpt: |
    unmerged (origin/dev): origin/feat-107-jira-oauth2-3lo, origin/feat-144-cross-repository-jiratoolkit-oauth2-3lo, origin/jira-crew

## Notes

- 16f633264f (github-reviewer resolves the ticket or feature id from the branch and title) is a precedent for mapping a feature to an external ticket key. It may be useful if Jira group tickets must be discoverable from the FEAT id.
