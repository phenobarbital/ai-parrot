---
id: FW-001
query_id: Q001
type: wiki_query
intent: "Orient: ledger issue model fields and lifecycle (open/claim/close statuses)."
executed_at: 2026-12-07T20:20:00Z
duration_ms: 3000
parent_id: null
depth: 0
---

# FW-001 — A ledger issue is {kind, severity, title, body, discovered_from, about} with statuses open/claimed/closed/superseded; no external-reference field exists

## Summary

Issues are created by an `issue.opened` event whose payload (`IssueOpenedPayload`) carries `title`, `body`,
`kind` (bug/tech_debt/feature_gap/vulnerability/lint), `severity` (critical/major/minor/low),
`discovered_from` (e.g. `task:TASK-3200`, `spec:FEAT-NNN`, `review:TASK-NNN`) and `about` (symbol/file ids).
The issue id is content-addressed: `issue:` + first 12 hex of sha1(`kind|title|discovered_from`). Status is one of
`open | claimed | closed | superseded`. The public row (`_issue_dict`) has no slot for an external tracker key
(no `jira_key`, `external_refs`, `labels` or `metadata`) — a Jira mapping must be stored somewhere new.
Wiki page `sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (file page, score n/a — reached via Q003 related);
query top hit for listing shape: `sym:packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py#_issue` (score 1.00).

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `IssueKind`, `IssueSeverity`, `IssueStatus`
  excerpt: |
    IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]
    IssueSeverity = Literal["critical", "major", "minor", "low"]
    IssueStatus = Literal["open", "claimed", "closed", "superseded"]

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `IssueOpenedPayload`
  excerpt: |
    class IssueOpenedPayload(BaseModel):
        title: str
        body: str
        kind: IssueKind = "bug"
        severity: IssueSeverity = "minor"
        discovered_from: str = Field(description="Source task/spec/review, e.g. task:TASK-3200, review:TASK-3200")
        about: list[str] = Field(default_factory=list, ...)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `compute_issue_id`
  excerpt: |
    raw_str = f"{kind}|{title}|{discovered_from}"
    return f"issue:{sha1[:12]}"

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 139-154
  symbol: `_issue_dict`
  excerpt: |
    return {"issue_id": issue_id, "title": ..., "status": ..., "kind": ..., "severity": ...,
            "acknowledged": ..., "discovered_from": ..., "about": [...], "claimed_by": ...,
            "closed_by": ..., "closed_reason": ..., "resolved_by": ...}

## Notes

- Issue ids are stable (content hash) — a good idempotency key for a Jira task (e.g. as a Jira label or summary prefix `[issue:abc123def456]`).
- `IssueClosedPayload` = {reason, closed_by, resolved_by?} — enough to write a Jira closing comment.
