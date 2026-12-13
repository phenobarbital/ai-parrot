---
id: F001
query_id: "Q010, Q001, Q008"
type: tree + wiki_page + wiki_query
intent: "List the ledger package files; Issue model: fields; is there an external_refs / labels / metadata slot for a Jira key?"
executed_at: 2026-12-07T20:20:00Z
duration_ms: 0
parent_id: null
depth: 1
merged_from: [FC-001, FW-001, FW-002]
---

# F001 — Issue model lives in ledger/events.py; no external-tracker slot; `issue.linked` declared but has no producer or reducer

## Summary

**[FC-001]** The ledger package (`packages/ai-parrot/src/parrot/knowledge/wiki/ledger/`, 17 modules, ~5.8k lines) has
**no `models.py`**: the issue model is the event payload set in `events.py`. An issue is created by an
`issue.opened` event whose payload carries only `title, body, kind, severity, discovered_from, about`;
there is **no field for an external tracker key** (no labels/metadata/external_refs). Issue ids are
deterministic (`issue:<sha1(kind|title|discovered_from)[:12]>`). `LedgerEventKind` already declares an
**`issue.linked`** kind, but no module in `ledger/` reduces or emits it (grep finds it only in the Literal) —
a natural, already-reserved slot for an issue → Jira-key link event. `LedgerEvent.payload` is a free
`dict[str, Any]`, so a new payload model needs no schema migration of the envelope.

**[FW-001]** Issues are created by an `issue.opened` event whose payload (`IssueOpenedPayload`) carries `title`, `body`,
`kind` (bug/tech_debt/feature_gap/vulnerability/lint), `severity` (critical/major/minor/low),
`discovered_from` (e.g. `task:TASK-3200`, `spec:FEAT-NNN`, `review:TASK-NNN`) and `about` (symbol/file ids).
The issue id is content-addressed: `issue:` + first 12 hex of sha1(`kind|title|discovered_from`). Status is one of
`open | claimed | closed | superseded`. The public row (`_issue_dict`) has no slot for an external tracker key
(no `jira_key`, `external_refs`, `labels` or `metadata`) — a Jira mapping must be stored somewhere new.
Wiki page `sym:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` (file page, score n/a — reached via Q003 related);
query top hit for listing shape: `sym:packages/ai-parrot/tests/sdd/test_fix_group_selection_docs.py#_issue` (score 1.00).

**[FW-002]** `LedgerEventKind` is a closed Literal of 12 kinds, including `issue.linked`. `LedgerIndex.apply_event` dispatches
only issue.opened/claimed/acknowledged/closed/superseded/unclaimed; `issue.linked` falls through as a no-op, and
a grep over `packages/ai-parrot/src/parrot/` finds `issue.linked` only at its declaration (events.py:14) — no payload
model, no writer. Events are content-addressed (`event_id` = sha1 of kind|subject|actor|ts|payload). Adding a payload
model (e.g. `IssueLinkedPayload{system:"jira", key, group_key}`) + a reducer that stores the external key on the issue
page would make the Jira mapping travel through the shared log like every other event.
Wiki pages: `file:packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`, `sym:...ledger/index.py#LedgerIndex.apply_event`;
corroborated by `file:sdd/state/FEAT-841/findings/F006-ledger-event-model-and-kinds.md` (score 1.00).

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

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `IssueKind`, `IssueSeverity`, `IssueStatus`
  excerpt: |
    IssueKind = Literal["bug", "tech_debt", "feature_gap", "vulnerability", "lint"]
    IssueSeverity = Literal["critical", "major", "minor", "low"]
    IssueStatus = Literal["open", "claimed", "closed", "superseded"]

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/service.py`
  lines: 139-154
  symbol: `_issue_dict`
  excerpt: |
    return {"issue_id": issue_id, "title": ..., "status": ..., "kind": ..., "severity": ...,
            "acknowledged": ..., "discovered_from": ..., "about": [...], "claimed_by": ...,
            "closed_by": ..., "closed_reason": ..., "resolved_by": ...}

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 155-176
  symbol: `LedgerIndex.apply_event`
  excerpt: |
    if event.kind == "issue.opened": ...
    elif event.kind == "issue.unclaimed": ...
    # task.*, spec.*, insight.* reduction is out of this task's scope ...
    # unknown kinds are ignored rather than raising so replay never breaks on a future event kind

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/index.py`
  lines: 264-274
  symbol: `LedgerIndex._apply_issue_closed`
  excerpt: |
    payload = IssueClosedPayload(**event.payload)
    state["status"] = "closed"; state["closed_by"] = payload.closed_by
    state["closed_reason"] = payload.reason; state["resolved_by"] = payload.resolved_by

- path: `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py`
  symbol: `compute_event_id`
  excerpt: |
    raw_str = f"{kind}|{subject}|{actor}|{ts}|{canonical_payload}"

## Notes

**[FC-001]**
- `issue.linked` is declared but unused in ledger/ — confirm no reducer in index.py handles it (FC-003).
- Groups for the Jira sync can key off `discovered_from` (`spec:FEAT-NNN`) — see FC-004 (fix_planner).
**[FW-001]**
- Issue ids are stable (content hash) — a good idempotency key for a Jira task (e.g. as a Jira label or summary prefix `[issue:abc123def456]`).
- `IssueClosedPayload` = {reason, closed_by, resolved_by?} — enough to write a Jira closing comment.
**[FW-002]**
- Reducers must stay pure and replayable (`LedgerIndex.rebuild` replays the whole log from offset 0) — a Jira network call must never live inside a reducer.
- [cross-lane: type=grep, intent=confirm no other producer of "issue.linked" in packages/ai-parrot-tools or scripts/]
- [merge] FW-001 citation `packages/ai-parrot/src/parrot/knowledge/wiki/ledger/events.py` `compute_issue_id` deduplicated; held by F001 (FC-001 `compute_issue_id`, `LedgerEvent`, lines 96-122).
