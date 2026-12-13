---
id: F012
query_id: "Q009"
type: wiki_query
intent: "Repo-level Jira configuration that a ledger sync would read (follow-up from 'ledger jira sync external tracker mapping')."
executed_at: 2026-12-07T20:37:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FW-012]
---

# F012 — sdd/config.json already declares `issue_tracker: "jira"` + `jira_host: trocglobal.atlassian.net`; SddConfig is `extra="forbid"` and has no project key / issue-type fields

## Summary

`parrot/sdd/config.py::SddConfig` (team-owned, "Secrets never belong here") has `issue_tracker: Literal["jira","none"]`
and `jira_host: str | None` (bare hostname, validated), plus a cross-field rule that `issue_tracker='jira'` requires
`jira_host`. This repo's `sdd/config.json` sets `issue_tracker: "jira"`, `jira_host: "trocglobal.atlassian.net"`.
There is no Jira project key, parent issue type, child issue type or done-transition setting; because the model is
`extra="forbid"`, adding them (e.g. a `jira` sub-model) is a schema change. Note the coupling: the ledger is
`wikitoolkit` (`parrot.knowledge.wiki`, configured by `WikiProjectConfig` / `.parrot/wiki*.json`, usable without git via
`from_dir`), while `SddConfig` belongs to `parrot.sdd`.
Wiki: `sym:packages/ai-parrot/src/parrot/sdd/config.py#SddConfig._lanes` (score 0.69), `file:packages/ai-parrot/src/parrot/sdd/config.py` (score 0.60).

## Citations

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 75-97
  symbol: `SddConfig`
  excerpt: |
    class SddConfig(BaseModel):
        """Team-owned SDD settings. Secrets never belong here."""
        model_config = ConfigDict(extra="forbid")
        ...
        issue_tracker: Literal["jira", "none"] = "none"
        jira_host: str | None = None

- path: `packages/ai-parrot/src/parrot/sdd/config.py`
  lines: 134-141
  symbol: `SddConfig._lanes`
  excerpt: |
    """Cross-field rules: distinct lanes, and a Jira host when Jira is the tracker."""
    if self.issue_tracker == "jira" and not self.jira_host:
        raise ValueError("issue_tracker='jira' requires jira_host")

- path: `sdd/config.json`
  excerpt: |
    "issue_tracker": "jira", "jira_host": "trocglobal.atlassian.net"

## Notes

- `jira_host` vs JiraToolkit's `JIRA_SERVER_URL` vs /sdd-tojira's `JIRA_INSTANCE` — three sources for the same host (FW-008).
- [citation-check: stale] packages/ai-parrot/src/parrot/sdd/config.py:75 — `class SddConfig(BaseModel):` is at line 48 (fields `issue_tracker`/`jira_host` at 58-59), `_lanes` at 107 with the jira cross-field rule at 113-114; the cited 75-97 / 134-141 ranges are stale line numbers. Content of the claim holds.
- [citation-check: stale] packages/ai-parrot/src/parrot/sdd/config.py:51 — `extra="forbid"` matches two models (lines 28 and 51); SddConfig's is line 51. Claim holds.
