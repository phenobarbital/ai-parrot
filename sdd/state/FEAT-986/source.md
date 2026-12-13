---
kind: inline
jira_key: null
fetched_at: 2026-12-07T00:00:00Z
summary_oneline: "wikitoolkit ledger export --jira: sync ledger issue groups to Jira (epic/ticket per group, task per issue), close Jira task on ledger close"
---

wikitoolkit-ledger-sync-jira -- add a "wikitoolkit ledger export --jira" to sync groups of issues
directly to Jira, the idea is syncing not by issue but by groups of feature and create a jira ticket
by group of issues, with jira tasks by issue, then when an issue is closed in ledger, also mark that
jira task as finished
