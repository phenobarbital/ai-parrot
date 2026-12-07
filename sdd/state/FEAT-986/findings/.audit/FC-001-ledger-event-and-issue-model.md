---
id: FC-001
query_id: Q010
type: tree
intent: "List the ledger package files; Issue model: fields; is there an external_refs / labels / metadata slot for a Jira key?"
executed_at: 2026-12-07T20:20:00Z
duration_ms: 900
parent_id: null
depth: 0
---

# FC-001 — Ledger package layout; issue model lives in events.py, no external-ref slot

## Summary

The ledger package (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/`, 17 modules, ~5.8k lines) has
**no `models.py`**: the issue model is the event payload set in `events.py`. An issue is created by an
`issue.opened` event whose payload carries only `title, body, kind, severity, discovered_from, about`;
there is **no field for an external tracker key** (no labels/metadata/external_refs). Issue ids are
deterministic (`issue:<sha1(kind|title|discovered_from)[:12]>`). `LedgerEventKind` already declares an
**`issue.linked`** kind, but no module in `ledger/` reduces or emits it (grep finds it only in the Literal) —
a natural, already-reserved slot for an issue → Jira-key link event. `LedgerEvent.payload` is a free
`dict[str, Any]`, so a new payload model needs no schema migration of the envelope.

## Citations

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 7-24
  symbol: `LedgerEventKind`
  excerpt: |
    LedgerEventKind = Literal[
        "issue.opened", "issue.claimed", "issue.acknowledged", "issue.closed",
        "issue.superseded", "issue.unclaimed", "issue.linked",
        "task.started", "task.closed", "spec.registered", "insight.recorded", "insight.superseded",
    ]
    IssueStatus = Literal["open", "claimed", "closed", "superseded"]

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 35-41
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
  lines: 69-72
  symbol: `IssueClosedPayload`
  excerpt: |
    class IssueClosedPayload(BaseModel):
        reason: str
        closed_by: str
        resolved_by: str | None = None  # e.g. task:TASK-3205

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  lines: 96-122
  symbol: `compute_issue_id`, `LedgerEvent`
  excerpt: |
    def compute_issue_id(kind, title, discovered_from) -> str:
        ... return f"issue:{sha1[:12]}"
    class LedgerEvent(BaseModel):
        kind: LedgerEventKind
        subject: str   # e.g. issue:3f8a1c9e, spec:FEAT-566
        actor: str
        payload: dict[str, Any] = Field(default_factory=dict)

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/`
  lines: n/a
  symbol: package listing
  excerpt: |
    events.py 122, store.py 144, operations.py 184, fix_planner.py 291, log.py 314, sdd_ingest.py 326,
    shared_log.py 374, sdd_meta.py 451, outbox.py 462, integration.py 666, index.py 701, service.py 839
    (+ listing, coder_reviews, coder_feedback, coder_suspensions). No models.py.

## Notes

- `issue.linked` is declared but unused in ledger/ — confirm no reducer in index.py handles it (FC-003).
- Groups for the Jira sync can key off `discovered_from` (`spec:FEAT-NNN`) — see FC-004 (fix_planner).
