"""FEAT-986: the issue.linked event — reducer, writer and row exposure."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload, LedgerEvent
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.shared_log import is_shareable
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy

EXPECTED_UNLINKED_KEYS = {
    "about",
    "acknowledged",
    "claimed_by",
    "closed_by",
    "closed_reason",
    "discovered_from",
    "issue_id",
    "kind",
    "resolved_by",
    "severity",
    "status",
    "title",
}


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """A LedgerService over an isolated temporary ledger root (same as test_ledger_list_issues.py)."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


LINK = IssueLinkedPayload(key="NAV-10", parent_key="NAV-1", group="FEAT-900")


async def test_issue_linked_sets_external(service: LedgerService) -> None:
    issue_id = await service.open_issue("T", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.link_issue(issue_id, LINK, "agent:test")
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["jira"] == LINK.model_dump()
    listed = await service.list_issues()
    assert len(listed) == 1
    assert listed[0]["jira"] == LINK.model_dump()
    events = [event for event, _offset in service.log.iter_events() if event.kind == "issue.linked"]
    assert len(events) == 1
    assert events[0].subject == issue_id
    assert events[0].payload == LINK.model_dump()


async def test_unlinked_row_has_no_jira_key(service: LedgerService, tmp_path: Path) -> None:
    issue_id = await service.open_issue("Unlinked", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    row = await service.get_issue(issue_id)
    assert row is not None
    assert "jira" not in row

    listed = await service.list_issues()
    assert len(listed) == 1
    assert "jira" not in listed[0]

    snapshot = tmp_path / "sdd" / "ledger" / "issues.jsonl"
    assert await service.export_snapshot(snapshot) is True
    exported = [json.loads(line) for line in snapshot.read_text(encoding="utf-8").splitlines() if line]
    assert len(exported) == 1
    assert set(exported[0].keys()) == EXPECTED_UNLINKED_KEYS


async def test_issue_linked_same_key_merges_done(service: LedgerService) -> None:
    issue_id = await service.open_issue("T", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.link_issue(issue_id, LINK, "agent:test")

    done_link = IssueLinkedPayload(key="NAV-10", parent_key=None, group="FEAT-900", done=True)
    assert await service.link_issue(issue_id, done_link, "agent:test")
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["jira"] == {
        "system": "jira",
        "key": "NAV-10",
        "parent_key": "NAV-1",
        "group": "FEAT-900",
        "done": True,
    }

    # A subsequent same-key event with done=False must keep done=True and existing parent_key.
    revert_attempt = IssueLinkedPayload(key="NAV-10", parent_key="NAV-99", group="FEAT-900", done=False)
    assert await service.link_issue(issue_id, revert_attempt, "agent:test")
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["jira"]["done"] is True
    assert row["jira"]["parent_key"] == "NAV-1"

    # A null parent_key is filled when a later same-key event supplies one.
    issue_no_parent = await service.open_issue("No parent", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#g"])
    assert await service.link_issue(
        issue_no_parent, IssueLinkedPayload(key="NAV-20", parent_key=None, group="FEAT-900"), "agent:test"
    )
    assert await service.link_issue(
        issue_no_parent, IssueLinkedPayload(key="NAV-20", parent_key="NAV-2", group="FEAT-900"), "agent:test"
    )
    row_no_parent = await service.get_issue(issue_no_parent)
    assert row_no_parent is not None
    assert row_no_parent["jira"]["parent_key"] == "NAV-2"
    assert row_no_parent["jira"]["done"] is False


async def test_issue_linked_other_key_ignored(service: LedgerService) -> None:
    issue_id = await service.open_issue("T", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.link_issue(issue_id, LINK, "agent:test")

    other = IssueLinkedPayload(key="NAV-99", parent_key="NAV-2", group="FEAT-901", done=True)
    assert await service.link_issue(issue_id, other, "agent:test")
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["jira"] == LINK.model_dump()


async def test_issue_linked_keeps_status(service: LedgerService) -> None:
    issue_id = await service.open_issue("Closed issue", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.close_issue(issue_id, "fixed", "agent:test")
    assert await service.link_issue(issue_id, LINK, "agent:test")
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["status"] == "closed"
    assert row["jira"] == LINK.model_dump()


async def test_link_issue_unknown_issue(service: LedgerService) -> None:
    assert await service.link_issue("issue:000000000000", LINK, "agent:test") is False
    assert list(service.log.iter_events()) == []

    # Direct reduction of an issue.linked event for a missing page is a no-op (spec rule R-a).
    orphan = LedgerEvent(
        kind="issue.linked",
        subject="issue:000000000000",
        actor="agent:test",
        payload=LINK.model_dump(),
    )
    await append_durably(service.log, orphan)
    assert await service.index.sync() == 1
    assert await service.get_issue("issue:000000000000") is None


async def test_link_event_is_shareable() -> None:
    event = LedgerEvent(
        kind="issue.linked",
        subject="issue:123456789abc",
        actor="agent:test",
        payload=LINK.model_dump(),
    )
    assert is_shareable(event) is True


async def test_rebuild_reproduces_link(service: LedgerService) -> None:
    issue_id = await service.open_issue("T", "b", "bug", "minor", "spec:FEAT-900", ["sym:a.py#f"])
    assert await service.link_issue(issue_id, LINK, "agent:test")
    done_link = IssueLinkedPayload(key="NAV-10", parent_key=None, group="FEAT-900", done=True)
    assert await service.link_issue(issue_id, done_link, "agent:test")

    applied = await service.index.rebuild()
    assert applied == 3
    row = await service.get_issue(issue_id)
    assert row is not None
    assert row["jira"] == {
        "system": "jira",
        "key": "NAV-10",
        "parent_key": "NAV-1",
        "group": "FEAT-900",
        "done": True,
    }
