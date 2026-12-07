---
id: FW-008
query_id: Q006
type: wiki_page
intent: "Jira client available in the repo (JiraToolkit create/transition)."
executed_at: 2026-12-07T20:30:00Z
duration_ms: 2000
parent_id: FW-007
depth: 1
---

# FW-008 — Two Jira credential conventions coexist: JiraToolkit reads JIRA_SERVER_URL/JIRA_TOKEN, /sdd-tojira's curl path reads JIRA_INSTANCE/JIRA_API_TOKEN

## Summary

JiraToolkit's recognized keys are `JIRA_SERVER_URL, JIRA_AUTH_TYPE, JIRA_USERNAME, JIRA_PASSWORD, JIRA_TOKEN, ...`
(navconfig then env). The /sdd-tojira (and /sdd-fromjira, /sdd-proposal Phase 0) curl fallback reads `JIRA_INSTANCE`,
`JIRA_USERNAME`, `JIRA_API_TOKEN`. A CLI command that reuses JiraToolkit inherits the first convention; one that copies
the /sdd-tojira curl recipe inherits the second. The spec must pick one (or map both) and document it.
Wiki: `sym:packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py#JiraToolkit`, `file:.agent/workflows/sdd-tojira.md`.

## Citations

- path: `packages/ai-parrot-tools/src/parrot_tools/jiratoolkit.py`
  lines: 775-4705
  symbol: `JiraToolkit`
  excerpt: |
    Configuration precedence for init parameters: 1) Explicit kwargs to __init__ 2) navconfig.config keys 3) Environment variables
    Recognized config/env keys: JIRA_SERVER_URL, JIRA_AUTH_TYPE, JIRA_USERNAME, JIRA_PASSWORD, JIRA_TOKEN, ...

- path: `.agent/workflows/sdd-tojira.md`
  lines: 65-78
  excerpt: |
    #   JIRA_INSTANCE  — e.g. https://your-org.atlassian.net/
    #   JIRA_USERNAME  — email for Jira Cloud
    #   JIRA_API_TOKEN — API token (Personal Access Token)

## Notes

- [cross-lane: type=grep, intent=JIRA_INSTANCE|JIRA_API_TOKEN usage in packages/ (Q018) to see which convention Python code uses]
