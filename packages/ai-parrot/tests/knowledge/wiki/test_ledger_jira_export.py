"""FEAT-986: ledger -> Jira exporter (planner, push, toolkit writer)."""

from __future__ import annotations

import json
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from parrot.knowledge.wiki.ledger import jira_export  # noqa: F401
from parrot.knowledge.wiki.ledger.events import IssueLinkedPayload, LedgerEvent
from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.integration import LedgerIntegrator
from parrot.knowledge.wiki.ledger.jira_export import (
    UNASSIGNED_GROUP,
    JiraSyncUnavailable,
    JiraToolkitWriter,
    _finish_comment,
    _task_description,
    _task_summary,
    build_writer,
    group_label,
    issue_label,
    plan_sync,
    push,
)
from parrot.knowledge.wiki.ledger.log import LedgerLog, append_durably
from parrot.knowledge.wiki.ledger.outbox import LedgerOutbox
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy
from parrot.sdd.config import JiraSyncSettings


class FakeJira:
    """In-memory JiraWriter: records calls, hands out PROJ-<n> keys, searchable by label."""

    def __init__(self) -> None:
        self.issues: dict[str, dict[str, Any]] = {}
        self.calls: list[tuple[str, Any]] = []
        self.finishable: bool = True
        self.fail_create_for: set[str] = set()  # summaries whose create raises RuntimeError

    async def find_by_label(self, label: str) -> list[str]:
        self.calls.append(("find_by_label", label))
        return [key for key, issue in self.issues.items() if label in issue["labels"]]

    async def create(
        self,
        *,
        issue_type: str,
        summary: str,
        description: str,
        labels: list[str],
        parent_key: str | None,
    ) -> str:
        self.calls.append(("create", summary))
        if summary in self.fail_create_for:
            raise RuntimeError("boom")
        key = f"PROJ-{len(self.issues) + 1}"
        self.issues[key] = {
            "type": issue_type,
            "summary": summary,
            "description": description,
            "labels": list(labels),
            "parent_key": parent_key,
            "status": "To Do",
            "comments": [],
        }
        return key

    async def finish(self, key: str, statuses: Sequence[str], comment: str) -> str | None:
        self.calls.append(("finish", key))
        issue = self.issues.setdefault(key, {"status": "To Do", "comments": [], "labels": []})
        if self.finishable and statuses:
            issue["status"] = statuses[0]
            issue["comments"].append(comment)
            return statuses[0]
        return None


def _row(
    issue_id: str,
    status: str,
    feature_id: str | None = "FEAT-900",
    jira: dict[str, Any] | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {"issue_id": issue_id, "title": f"T {issue_id}", "status": status, "feature_id": feature_id}
    if jira is not None:
        row["jira"] = jira
    return row


def test_labels() -> None:
    assert group_label("ledger", "FEAT-900") == "ledger-feature-FEAT-900"
    assert group_label("ledger", UNASSIGNED_GROUP) == "ledger-unassigned"
    assert issue_label("ledger", "issue:aaaaaaaaaaaa") == "ledger-issue-aaaaaaaaaaaa"


def _repository_git(root: Path, *args: str) -> str:
    """Run Git against an isolated test repository and return stdout."""
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        check=True,
        capture_output=True,
        text=True,
        timeout=30,
    )
    return result.stdout.strip()


def _jira_delivery_repositories(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create a configured bare dev remote and two independent producer clones."""
    origin = tmp_path / "origin.git"
    subprocess.run(
        ["git", "init", "--bare", "--initial-branch=dev", str(origin)],
        check=True,
        capture_output=True,
        timeout=30,
    )
    seed = tmp_path / "seed"
    _repository_git(tmp_path, "clone", str(origin), str(seed))
    _repository_git(seed, "config", "user.name", "Jira Delivery Test")
    _repository_git(seed, "config", "user.email", "jira-delivery@example.test")
    config = {
        "base_branch": "dev",
        "issue_tracker": "jira",
        "jira_host": "jira.example.invalid",
        "jira": {"project": "PROJ"},
    }
    config_path = seed / "sdd" / "config.json"
    config_path.parent.mkdir(parents=True)
    config_path.write_text(json.dumps(config, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    index_dir = seed / "sdd" / "tasks" / "index"
    index_dir.mkdir(parents=True)
    for feature_id, task_id in (("FEAT-1201", "TASK-1201"), ("FEAT-1202", "TASK-1202")):
        (index_dir / f"{feature_id.lower()}.json").write_text(
            json.dumps({"feature_id": feature_id, "tasks": [{"id": task_id}]}, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    _repository_git(seed, "add", "sdd/config.json", "sdd/tasks/index")
    _repository_git(seed, "commit", "-m", "seed Jira delivery repository")
    _repository_git(seed, "push", "origin", "dev")

    first = tmp_path / "producer-one"
    second = tmp_path / "producer-two"
    for clone in (first, second):
        _repository_git(tmp_path, "clone", str(origin), str(clone))
        _repository_git(clone, "config", "user.name", "Jira Delivery Test")
        _repository_git(clone, "config", "user.email", "jira-delivery@example.test")
    return origin, first, second


def _delivery_service(repo: Path) -> LedgerService:
    """Return a real service whose shared root is the producer checkout."""
    return LedgerService.from_dir(
        repo / ".parrot" / "ledger",
        sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0),
    )


async def _sealed_delivery(repo: Path) -> tuple[LedgerOutbox, Any]:
    """Seal all currently pending local events for delivery from ``repo``."""
    outbox = LedgerOutbox(repo / ".parrot" / "ledger")
    batch = await outbox.prepare(
        repo_root=repo,
        source_ref="HEAD",
        source_head=_repository_git(repo, "rev-parse", "HEAD"),
    )
    assert batch is not None
    return outbox, batch


def _log_events(raw: bytes) -> list[LedgerEvent]:
    """Decode complete JSONL bytes captured from a local or shared ledger."""
    return [LedgerEvent.model_validate_json(line) for line in raw.splitlines() if line]


async def test_prior_feature_membership(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Publish a new opening against archive and terminal history and count Bug requests."""
    origin, first, second = _jira_delivery_repositories(tmp_path)
    jira = FakeJira()
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.integration._sandboxed", lambda: False)
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda _settings: jira)

    first_service = _delivery_service(first)
    local_config = first / ".parrot" / "config.json"
    local_config.write_text(json.dumps({"sdd_jira_auto_create": False}), encoding="utf-8")
    historical_id = await _open(first_service, "historical first member", "spec:FEAT-1300")
    assert await first_service.close_issue(historical_id, "already fixed", "agent:test")
    historical_bytes = Path(first_service.log.path).read_bytes()
    historical_events = _log_events(historical_bytes)
    assert "jira_auto_eligible" not in historical_events[0].payload
    outbox, delayed_batch = await _sealed_delivery(first)

    # Enabling after sealing cannot make the delayed first member eligible.
    local_config.write_text(json.dumps({"sdd_jira_auto_create": True}), encoding="utf-8")
    report = await LedgerIntegrator(first, outbox).integrate(delayed_batch)
    assert report.status == "delivered"
    assert await outbox.receipt_for(delayed_batch.batch_id) is not None
    assert jira.calls == []

    # Archive the terminal history and remove the derived snapshot. The next delivery must
    # rebuild from the complete archive, not infer a new first member from the missing index.
    _repository_git(first, "pull", "--ff-only", "origin", "dev")
    archive = first / "sdd" / "ledger" / "archive" / "events-2026_12.jsonl"
    archive.parent.mkdir(parents=True)
    events_path = first / "sdd" / "ledger" / "events.jsonl"
    events_path.replace(archive)
    _repository_git(first, "add", archive.relative_to(first).as_posix())
    _repository_git(first, "rm", "sdd/ledger/events.jsonl", "sdd/ledger/issues.jsonl")
    _repository_git(first, "commit", "-m", "archive historical ledger group")
    _repository_git(first, "push", "origin", "dev")
    archived_before = _repository_git(origin, "show", "refs/heads/dev:sdd/ledger/archive/events-2026_12.jsonl")

    second_service = _delivery_service(second)
    reopened_id = await _open(second_service, "later member", "spec:FEAT-1300")
    duplicate_id = await _open(second_service, "historical first member", "spec:FEAT-1300")
    unassigned_id = await _open(second_service, "unassigned", "direct:note")
    unresolved_id = await _open(second_service, "unknown owner", "task:TASK-9999")
    deferred_id = await _open(second_service, "must defer", "spec:FEAT-1400")
    second_outbox, second_batch = await _sealed_delivery(second)

    second_report = await LedgerIntegrator(second, second_outbox).integrate(second_batch)

    assert second_report.status == "delivered"
    assert await second_outbox.receipt_for(second_batch.batch_id) is not None
    assert jira.calls == []
    assert duplicate_id == historical_id
    assert len({historical_id, reopened_id, unassigned_id, unresolved_id, deferred_id}) == 5
    assert _repository_git(origin, "show", "refs/heads/dev:sdd/ledger/archive/events-2026_12.jsonl") == archived_before
    assert archived_before.encode("utf-8") + b"\n" == historical_bytes


async def test_shared_delivery_creates_one_bug_per_new_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Three shared openings in two groups produce two Bugs and retain manual export semantics."""
    origin, first, second = _jira_delivery_repositories(tmp_path)
    jira = FakeJira()
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.integration._sandboxed", lambda: False)
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda _settings: jira)
    first_service = _delivery_service(first)
    second_service = _delivery_service(second)

    first_id = await _open(first_service, "direct first", "spec:FEAT-1201")
    sibling_id = await _open(second_service, "concurrent sibling", "task:TASK-1201")
    review_id = await _open(second_service, "review group", "review:TASK-1202")
    first_bytes = Path(first_service.log.path).read_bytes()
    second_bytes = Path(second_service.log.path).read_bytes()
    first_events = _log_events(first_bytes)
    second_events = _log_events(second_bytes)
    assert all(event.payload.get("jira_auto_eligible") is True for event in first_events + second_events)
    first_outbox, first_batch = await _sealed_delivery(first)
    second_outbox, second_batch = await _sealed_delivery(second)

    first_report = await LedgerIntegrator(first, first_outbox).integrate(first_batch)
    second_report = await LedgerIntegrator(second, second_outbox).integrate(second_batch)

    assert first_report.status == second_report.status == "delivered"
    assert await first_outbox.receipt_for(first_batch.batch_id) is not None
    assert await second_outbox.receipt_for(second_batch.batch_id) is not None
    creates = [call for call in jira.calls if call[0] == "create"]
    assert len(creates) == 2
    assert {issue["type"] for issue in jira.issues.values()} == {"Bug"}
    assert {issue["summary"] for issue in jira.issues.values()} == {
        "[FEAT-1201] FEAT-1201",
        "[FEAT-1202] FEAT-1202",
    }
    for issue in jira.issues.values():
        assert issue["parent_key"] is None
        assert len(issue["labels"]) == 1
        assert "-sdd-" in issue["labels"][0]
        assert "ledger-feature-" not in issue["labels"][0]
        assert "ledger-issue-" not in issue["labels"][0]

    shared_bytes = _repository_git(origin, "show", "refs/heads/dev:sdd/ledger/events.jsonl").encode("utf-8") + b"\n"
    shared_events = _log_events(shared_bytes)
    assert {event.event_id for event in shared_events} == {event.event_id for event in first_events + second_events}
    assert first_bytes == Path(first_service.log.path).read_bytes()
    assert second_bytes == Path(second_service.log.path).read_bytes()
    intents = {
        feature_id: json.loads(
            _repository_git(origin, "show", f"refs/heads/dev:sdd/state/jira-auto/group/{feature_id}.json")
        )
        for feature_id in ("FEAT-1201", "FEAT-1202")
    }
    assert intents["FEAT-1201"]["event_id"] == first_events[0].event_id
    assert intents["FEAT-1202"]["event_id"] == second_events[1].event_id
    assert all(intent["issue_type"] == "Bug" for intent in intents.values())
    for feature_id in intents:
        receipt = json.loads(
            _repository_git(origin, "show", f"refs/heads/sdd-jira-receipts:receipts/group/{feature_id}.json")
        )
        assert receipt["status"] == "confirmed"
        assert receipt["key"] in jira.issues

    # Automatic group Bugs do not create per-issue links. The existing explicit exporter
    # still plans each issue and retains its Epic/Task labels when run afterwards.
    rows = [*await first_service.list_issues(), *await second_service.list_issues()]
    assert {row["issue_id"] for row in rows} == {first_id, sibling_id, review_id}
    assert all("jira" not in row for row in rows)
    actions = plan_sync(rows)
    assert [action.action for action in actions] == ["create", "create", "create"]
    assert {action.group for action in actions} == {"FEAT-1201", "FEAT-1202"}

    manual_jira = FakeJira()
    await push(first_service, manual_jira, JiraSyncSettings(project="PROJ"))
    await push(second_service, manual_jira, JiraSyncSettings(project="PROJ"))
    assert sum(issue["type"] == "Epic" for issue in manual_jira.issues.values()) == 2
    assert sum(issue["type"] == "Task" for issue in manual_jira.issues.values()) == 3
    assert {label for issue in manual_jira.issues.values() for label in issue["labels"]} >= {
        group_label("ledger", "FEAT-1201"),
        group_label("ledger", "FEAT-1202"),
        issue_label("ledger", first_id),
        issue_label("ledger", sibling_id),
        issue_label("ledger", review_id),
    }

    # The focused link written after an automatic spec publication remains the same
    # frontmatter contract consumed by the existing manual spec-export procedure.
    from parrot.sdd.jira_auto import _linked_source, _source_details

    spec_source = "---\ntype: feature\n---\n# Automatically linked\n"
    linked_source = _linked_source(spec_source, "spec", "PROJ-77")
    assert linked_source is not None
    assert linked_source.startswith("---\njira: PROJ-77\n")
    spec_path = tmp_path / "sdd" / "specs" / "automatic.spec.md"
    spec_path.parent.mkdir(parents=True)
    spec_path.write_text(linked_source, encoding="utf-8")
    assert _source_details(tmp_path, Path("sdd/specs/automatic.spec.md"), object()) == (
        "spec",
        "automatic",
        "PROJ-77",
    )


async def test_failed_push_and_lost_response_recover_without_redelivery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Jira waits for a verified push, and a lost response recovers without another POST."""

    class _LostResponseJira(FakeJira):
        def __init__(self) -> None:
            super().__init__()
            self.lose_response = True

        async def create(self, **kwargs: Any) -> str:
            key = await super().create(**kwargs)
            if self.lose_response:
                self.lose_response = False
                raise RuntimeError("response lost after create")
            return key

    origin, first, _ = _jira_delivery_repositories(tmp_path)
    jira = _LostResponseJira()
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.integration._sandboxed", lambda: False)
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda _settings: jira)
    service = _delivery_service(first)
    await _open(service, "push then recover", "spec:FEAT-1500")
    outbox, batch = await _sealed_delivery(first)
    integrator = LedgerIntegrator(first, outbox)

    _repository_git(first, "remote", "set-url", "origin", str(first / "missing-origin.git"))
    failed = await integrator.integrate(batch)
    assert failed.status == "pending"
    assert failed.error_code == "push-failed"
    assert jira.calls == []
    assert await outbox.receipt_for(batch.batch_id) is None

    _repository_git(first, "remote", "set-url", "origin", str(origin))
    delivered = await integrator.integrate(batch)
    assert delivered.status == "delivered"
    assert await outbox.receipt_for(batch.batch_id) is not None
    assert [call[0] for call in jira.calls].count("create") == 1
    assert len(jira.issues) == 1

    from parrot.sdd.jira_auto import dispatch

    assert await dispatch(first, "dev") == 0
    recovered = json.loads(
        _repository_git(origin, "show", "refs/heads/sdd-jira-receipts:receipts/group/FEAT-1500.json")
    )
    assert recovered["status"] == "confirmed"
    assert recovered["key"] in jira.issues
    assert [call[0] for call in jira.calls].count("create") == 1

    replay = await integrator.integrate(batch)
    assert replay.status == "already_delivered"
    assert replay.added == 0
    assert [call[0] for call in jira.calls].count("create") == 1


@pytest.mark.parametrize("marker", [None, False, True])
def test_jira_origin_marker_canonical_bytes(marker: bool | None) -> None:
    """Absent, false and true markers retain their exact canonical bytes and event identity."""
    payload: dict[str, Any] = {
        "title": "marker",
        "body": "body",
        "kind": "bug",
        "severity": "minor",
        "discovered_from": "spec:FEAT-1600",
        "about": [],
    }
    if marker is not None:
        payload["jira_auto_eligible"] = marker
    event = LedgerEvent(
        kind="issue.opened",
        subject=f"issue:marker-{marker}",
        actor="agent:test",
        ts="2026-12-23T00:00:00+00:00",
        payload=payload,
    )
    before = (json.dumps(event.model_dump(), sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    replayed = LedgerEvent.model_validate_json(before)
    after = (json.dumps(replayed.model_dump(), sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")

    assert replayed.event_id == event.event_id
    assert after == before
    if marker is None:
        assert b"jira_auto_eligible" not in before
    else:
        assert replayed.payload["jira_auto_eligible"] is marker


def test_plan_create_finish_none() -> None:
    linked = {"system": "jira", "key": "PROJ-10", "parent_key": "PROJ-1", "group": "FEAT-900", "done": False}
    linked_done = {"system": "jira", "key": "PROJ-11", "parent_key": "PROJ-1", "group": "FEAT-900", "done": True}

    cases: list[tuple[str, dict[str, Any] | None, str]] = [
        ("open", None, "create"),
        ("open", linked, "none"),
        ("open", linked_done, "none"),
        ("claimed", None, "create"),
        ("claimed", linked, "none"),
        ("claimed", linked_done, "none"),
        ("closed", None, "none"),
        ("closed", linked, "finish"),
        ("closed", linked_done, "none"),
        ("superseded", None, "none"),
        ("superseded", linked, "finish"),
        ("superseded", linked_done, "none"),
    ]
    rows = [
        _row(f"issue:{idx:012x}", status, feature_id="FEAT-900" if idx % 2 == 0 else None, jira=link)
        for idx, (status, link, _) in enumerate(cases)
    ]

    actions = plan_sync(rows)

    assert len(actions) == len(cases)
    for idx, (action, (status, link, expected_action)) in enumerate(zip(actions, cases, strict=True)):
        assert action.issue_id == f"issue:{idx:012x}"
        assert action.group == ("FEAT-900" if idx % 2 == 0 else UNASSIGNED_GROUP)
        assert action.status == status
        assert action.action == expected_action
        assert action.jira_key == (link["key"] if link else None)
        assert action.parent_key == (link["parent_key"] if link else None)


def test_plan_close_only_never_creates() -> None:
    linked = {"system": "jira", "key": "PROJ-20", "parent_key": "PROJ-1", "group": "FEAT-900", "done": False}
    rows = [
        _row("issue:000000000001", "open"),
        _row("issue:000000000002", "claimed"),
        _row("issue:000000000003", "closed", jira=linked),
        _row("issue:000000000004", "superseded", jira=linked),
        _row("issue:000000000005", "closed"),
    ]

    actions = plan_sync(rows, close_only=True)

    assert [a.action for a in actions] == ["none", "none", "finish", "finish", "none"]
    assert all(a.action != "create" for a in actions)


def test_plan_filters() -> None:
    rows = [
        _row("issue:000000000001", "open", feature_id="FEAT-900"),
        _row("issue:000000000002", "open", feature_id="FEAT-901"),
        _row("issue:000000000003", "open", feature_id=None),
        _row("issue:000000000004", "open", feature_id="FEAT-900"),
    ]

    by_feature = plan_sync(rows, features=("FEAT-900",))
    assert [a.issue_id for a in by_feature] == ["issue:000000000001", "issue:000000000004"]

    unassigned_only = plan_sync(rows, features=(UNASSIGNED_GROUP,))
    assert [a.issue_id for a in unassigned_only] == ["issue:000000000003"]
    assert unassigned_only[0].group == UNASSIGNED_GROUP

    by_issue = plan_sync(rows, issue_ids=("issue:000000000002", "issue:000000000003"))
    assert [a.issue_id for a in by_issue] == ["issue:000000000002", "issue:000000000003"]

    both = plan_sync(rows, features=("FEAT-900",), issue_ids=("issue:000000000004", "issue:000000000002"))
    assert [a.issue_id for a in both] == ["issue:000000000004"]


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


@pytest.fixture
def settings() -> JiraSyncSettings:
    return JiraSyncSettings(project="PROJ")


async def _open(service: LedgerService, title: str, source: str = "spec:FEAT-900") -> str:
    return await service.open_issue(title, "body", "bug", "minor", source, [f"sym:a.py#{title}"])


async def test_push_creates_epic_once_per_group(service: LedgerService, settings: JiraSyncSettings) -> None:
    a, b = await _open(service, "one"), await _open(service, "two")
    jira = FakeJira()
    report = await push(service, jira, settings)
    assert sorted(o.outcome for o in report.outcomes) == ["created", "created"]
    epics = [i for i in jira.issues.values() if i["type"] == "Epic"]
    assert len(epics) == 1 and len(jira.issues) == 3
    assert epics[0]["summary"] == "[FEAT-900] Ledger issues"
    assert epics[0]["labels"] == ["ledger-feature-FEAT-900"]
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[a]["jira"]["parent_key"] == rows[b]["jira"]["parent_key"] == report.epics["FEAT-900"]
    task_a = jira.issues[rows[a]["jira"]["key"]]
    assert task_a["summary"] == f"[{a.removeprefix('issue:')}] one"
    assert "body" in task_a["description"]
    assert f"Issue ID: {a}" in task_a["description"]
    assert task_a["labels"] == [issue_label("ledger", a)]

    # Second push with no ledger change does nothing.
    jira.calls.clear()
    second = await push(service, jira, settings)
    assert second.outcomes == []
    assert jira.calls == []


async def test_push_reuses_epic_from_sibling_link(service: LedgerService, settings: JiraSyncSettings) -> None:
    a, b = await _open(service, "sibling-linked"), await _open(service, "sibling-new")
    assert await service.link_issue(
        a, IssueLinkedPayload(key="PROJ-10", parent_key="PROJ-1", group="FEAT-900"), "agent:test"
    )
    jira = FakeJira()
    report = await push(service, jira, settings, issue_ids=(b,))
    assert len(report.outcomes) == 1
    assert report.outcomes[0].outcome == "created"
    assert ("find_by_label", "ledger-feature-FEAT-900") not in jira.calls
    assert not any(issue["type"] == "Epic" for issue in jira.issues.values())
    assert report.epics == {"FEAT-900": "PROJ-1"}
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[b]["jira"]["parent_key"] == "PROJ-1"


async def test_push_reuses_epic_found_by_label(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "needs-task")
    jira = FakeJira()
    existing_epic = await jira.create(
        issue_type="Epic",
        summary="Pre-existing epic",
        description="already there",
        labels=[group_label("ledger", "FEAT-900")],
        parent_key=None,
    )
    jira.calls.clear()

    report = await push(service, jira, settings)
    assert len(report.outcomes) == 1
    assert report.outcomes[0].outcome == "created"
    assert report.epics == {"FEAT-900": existing_epic}
    assert sum(1 for issue in jira.issues.values() if issue["type"] == "Epic") == 1
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[a]["jira"]["parent_key"] == existing_epic


async def test_push_ambiguous_epic_fails_group(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "dup-one", "spec:FEAT-900")
    b = await _open(service, "dup-two", "spec:FEAT-900")
    c = await _open(service, "other-group", "spec:FEAT-901")
    jira = FakeJira()
    for idx in range(2):
        await jira.create(
            issue_type="Epic",
            summary=f"Dup epic {idx}",
            description="dup",
            labels=[group_label("ledger", "FEAT-900")],
            parent_key=None,
        )
    jira.calls.clear()

    report = await push(service, jira, settings)
    outcomes = {o.issue_id: o for o in report.outcomes}
    assert outcomes[a].outcome == "error"
    assert outcomes[b].outcome == "error"
    assert "ledger-feature-FEAT-900" in outcomes[a].detail
    assert outcomes[a].detail == outcomes[b].detail
    # Group label searched only once despite two issues in the group.
    epic_searches = [call for call in jira.calls if call == ("find_by_label", "ledger-feature-FEAT-900")]
    assert len(epic_searches) == 1
    # Unrelated group still succeeds.
    assert outcomes[c].outcome == "created"
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert "jira" not in rows[a]
    assert "jira" not in rows[b]
    assert "jira" in rows[c]


async def test_push_links_existing_task(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "already-in-jira")
    b = await _open(service, "ambiguous-task")
    jira = FakeJira()
    epic_key = await jira.create(
        issue_type="Epic",
        summary="[FEAT-900] Ledger issues",
        description="epic",
        labels=[group_label("ledger", "FEAT-900")],
        parent_key=None,
    )
    existing_task = await jira.create(
        issue_type="Task",
        summary="Existing task",
        description="existing",
        labels=[issue_label("ledger", a)],
        parent_key=epic_key,
    )
    for idx in range(2):
        await jira.create(
            issue_type="Task",
            summary=f"Ambiguous {idx}",
            description="dup",
            labels=[issue_label("ledger", b)],
            parent_key=epic_key,
        )
    jira.calls.clear()

    report = await push(service, jira, settings)
    outcomes = {o.issue_id: o for o in report.outcomes}
    assert outcomes[a].outcome == "linked-existing"
    assert outcomes[a].jira_key == existing_task
    assert outcomes[b].outcome == "error"
    assert "ambiguous" in outcomes[b].detail
    assert not any(op == "create" for op, _ in jira.calls)
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[a]["jira"]["key"] == existing_task
    assert rows[a]["jira"]["parent_key"] == epic_key
    assert "jira" not in rows[b]


async def test_push_unassigned_group(service: LedgerService, settings: JiraSyncSettings) -> None:
    issue_id = await _open(service, "orphan", source="unknown:source")
    jira = FakeJira()
    report = await push(service, jira, settings)
    assert len(report.outcomes) == 1
    assert report.outcomes[0].outcome == "created"
    assert report.outcomes[0].group == UNASSIGNED_GROUP
    epic_key = report.epics[UNASSIGNED_GROUP]
    epic = jira.issues[epic_key]
    assert epic["type"] == "Epic"
    assert epic["summary"] == settings.unassigned_epic_title
    assert epic["labels"] == ["ledger-unassigned"]
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert rows[issue_id]["jira"]["group"] == UNASSIGNED_GROUP
    assert rows[issue_id]["jira"]["parent_key"] == epic_key


async def test_push_finish_marks_done(service: LedgerService, settings: JiraSyncSettings) -> None:
    issue_id = await _open(service, "to-close")
    jira = FakeJira()
    first = await push(service, jira, settings)
    task_key = first.outcomes[0].jira_key
    assert task_key is not None
    epic_key = first.epics["FEAT-900"]

    assert await service.close_issue(issue_id, "fixed in PR", "agent:closer", resolved_by="task:TASK-999")
    second = await push(service, jira, settings)
    assert len(second.outcomes) == 1
    assert second.outcomes[0].outcome == "finished"
    assert second.outcomes[0].jira_key == task_key
    assert jira.issues[task_key]["status"] == "Done"
    assert len(jira.issues[task_key]["comments"]) == 1
    comment = jira.issues[task_key]["comments"][0]
    assert "fixed in PR" in comment
    assert "task:TASK-999" in comment
    assert "agent:closer" in comment

    rows = {r["issue_id"]: r for r in await service.list_issues(("open", "claimed", "closed", "superseded"))}
    assert rows[issue_id]["jira"]["done"] is True
    assert rows[issue_id]["jira"]["parent_key"] == epic_key
    assert rows[issue_id]["jira"]["group"] == "FEAT-900"

    jira.calls.clear()
    third = await push(service, jira, settings)
    assert third.outcomes == []
    assert jira.calls == []


async def test_push_finish_superseded_statuses(service: LedgerService) -> None:
    issue_id = await _open(service, "to-supersede")
    custom_settings = JiraSyncSettings(project="PROJ", done_statuses=["Done"], superseded_statuses=["Won't Do"])
    jira = FakeJira()
    first = await push(service, jira, custom_settings)
    task_key = first.outcomes[0].jira_key
    assert task_key is not None

    event = LedgerEvent(kind="issue.superseded", subject=issue_id, actor="agent:test", payload={})
    await append_durably(service.log, event)
    await service.index.sync()

    second = await push(service, jira, custom_settings)
    assert len(second.outcomes) == 1
    assert second.outcomes[0].outcome == "finished"
    assert jira.issues[task_key]["status"] == "Won't Do"
    rows = {r["issue_id"]: r for r in await service.list_issues(("open", "claimed", "closed", "superseded"))}
    assert rows[issue_id]["jira"]["done"] is True


async def test_push_finish_no_transition(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "cannot-finish")
    b = await _open(service, "open-sibling")
    jira = FakeJira()
    assert await service.link_issue(
        a, IssueLinkedPayload(key="PROJ-50", parent_key="PROJ-1", group="FEAT-900"), "agent:test"
    )
    assert await service.close_issue(a, "done", "agent:test")
    jira.finishable = False

    report = await push(service, jira, settings)
    outcomes = {o.issue_id: o for o in report.outcomes}
    assert outcomes[a].outcome == "error"
    assert outcomes[a].jira_key == "PROJ-50"
    assert "no matching transition" in outcomes[a].detail
    # Loop continues for subsequent actions.
    assert outcomes[b].outcome == "created"
    rows = {r["issue_id"]: r for r in await service.list_issues(("open", "claimed", "closed", "superseded"))}
    assert rows[a]["jira"]["done"] is False


async def test_push_dry_run_calls_nothing(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "dry-create")
    b = await _open(service, "dry-finish")
    assert await service.link_issue(
        b, IssueLinkedPayload(key="PROJ-77", parent_key="PROJ-1", group="FEAT-900"), "agent:test"
    )
    assert await service.close_issue(b, "resolved", "agent:test")

    jira = FakeJira()
    report = await push(service, jira, settings, dry_run=True)
    assert report.dry_run is True
    assert jira.calls == []
    outcomes = {o.issue_id: o for o in report.outcomes}
    assert outcomes[a].outcome == "would-create"
    assert outcomes[a].jira_key is None
    assert outcomes[b].outcome == "would-finish"
    assert outcomes[b].jira_key == "PROJ-77"
    rows = {r["issue_id"]: r for r in await service.list_issues(("open", "claimed", "closed", "superseded"))}
    assert "jira" not in rows[a]
    assert rows[b]["jira"]["done"] is False

    # dry_run also allows writer=None.
    none_report = await push(service, None, settings, dry_run=True)
    assert [(o.issue_id, o.outcome) for o in none_report.outcomes] == [(o.issue_id, o.outcome) for o in report.outcomes]


async def test_push_error_isolated(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "fails-create")
    b = await _open(service, "succeeds-create")
    jira = FakeJira()
    jira.fail_create_for.add(f"[{a.removeprefix('issue:')}] fails-create")

    report = await push(service, jira, settings)
    outcomes = {o.issue_id: o for o in report.outcomes}
    assert outcomes[a].outcome == "error"
    assert "boom" in outcomes[a].detail
    assert outcomes[b].outcome == "created"
    rows = {r["issue_id"]: r for r in await service.list_issues()}
    assert "jira" not in rows[a]
    assert rows[b]["jira"]["key"] == outcomes[b].jira_key


async def test_push_unavailable_skips_rest(service: LedgerService, settings: JiraSyncSettings) -> None:
    class _UnavailableJira(FakeJira):
        async def create(
            self,
            *,
            issue_type: str,
            summary: str,
            description: str,
            labels: list[str],
            parent_key: str | None,
        ) -> str:
            self.calls.append(("create", summary))
            raise JiraSyncUnavailable("401 Unauthorized")

    a = await _open(service, "first", "spec:FEAT-900")
    b = await _open(service, "second", "spec:FEAT-900")
    c = await _open(service, "third", "spec:FEAT-901")
    jira = _UnavailableJira()

    report = await push(service, jira, settings)
    assert len(report.outcomes) == 3
    assert report.outcomes[0].outcome == "error"
    assert "401 Unauthorized" in report.outcomes[0].detail
    assert [o.outcome for o in report.outcomes[1:]] == ["skipped", "skipped"]
    assert all("401 Unauthorized" in o.detail for o in report.outcomes[1:])
    assert {o.issue_id for o in report.outcomes} == {a, b, c}
    # Only the first failing action touched Jira.
    assert [op for op, _ in jira.calls] == ["find_by_label", "create"]


async def test_push_filters_and_close_only(service: LedgerService, settings: JiraSyncSettings) -> None:
    a = await _open(service, "f900-open", "spec:FEAT-900")
    b = await _open(service, "f901-open", "spec:FEAT-901")
    assert await service.link_issue(
        b, IssueLinkedPayload(key="PROJ-88", parent_key="PROJ-2", group="FEAT-901"), "agent:test"
    )
    assert await service.close_issue(b, "done", "agent:test")

    jira = FakeJira()
    close_report = await push(service, jira, settings, close_only=True)
    assert [(o.issue_id, o.outcome) for o in close_report.outcomes] == [(b, "finished")]

    feat_report = await push(service, jira, settings, features=("FEAT-900",))
    assert [(o.issue_id, o.outcome) for o in feat_report.outcomes] == [(a, "created")]


async def test_push_then_close_then_push(tmp_path: Path, settings: JiraSyncSettings) -> None:
    svc = LedgerService.from_dir(tmp_path / "ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0))
    a = await _open(svc, "first-issue")
    b = await _open(svc, "second-issue")
    jira = FakeJira()

    first = await push(svc, jira, settings)
    assert sorted(o.outcome for o in first.outcomes) == ["created", "created"]
    assert len(jira.issues) == 3

    assert await svc.close_issue(a, "resolved", "agent:sdd-done", resolved_by="task:TASK-1")
    second = await push(svc, jira, settings)
    assert [(o.issue_id, o.outcome) for o in second.outcomes] == [(a, "finished")]
    rows = {r["issue_id"]: r for r in await svc.list_issues(("open", "claimed", "closed", "superseded"))}
    assert jira.issues[rows[a]["jira"]["key"]]["status"] == "Done"
    assert rows[a]["jira"]["done"] is True
    assert rows[b]["jira"]["done"] is False

    jira.calls.clear()
    third = await push(svc, jira, settings)
    assert third.outcomes == []
    assert jira.calls == []


async def test_second_clone_does_not_duplicate(tmp_path: Path, settings: JiraSyncSettings) -> None:
    clone_one = LedgerService.from_dir(tmp_path / "clone1", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0))
    clone_two = LedgerService.from_dir(tmp_path / "clone2", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0))
    a1, b1 = await _open(clone_one, "shared-one"), await _open(clone_one, "shared-two")
    a2, b2 = await _open(clone_two, "shared-one"), await _open(clone_two, "shared-two")
    assert (a1, b1) == (a2, b2)

    jira = FakeJira()
    first = await push(clone_one, jira, settings)
    assert sorted(o.outcome for o in first.outcomes) == ["created", "created"]
    assert len(jira.issues) == 3

    jira.calls.clear()
    second = await push(clone_two, jira, settings)
    assert sorted(o.outcome for o in second.outcomes) == ["linked-existing", "linked-existing"]
    assert len(jira.issues) == 3
    assert not any(op == "create" for op, _ in jira.calls)

    rows_one = {r["issue_id"]: r for r in await clone_one.list_issues()}
    rows_two = {r["issue_id"]: r for r in await clone_two.list_issues()}
    assert rows_one[a1]["jira"] == rows_two[a2]["jira"]
    assert rows_one[b1]["jira"] == rows_two[b2]["jira"]


def _stub_toolkit() -> MagicMock:
    toolkit = MagicMock()
    toolkit.jira_search_issues = AsyncMock(return_value={"status": "empty", "data": {"total": 0, "issues": []}})
    toolkit.jira_create_issue = AsyncMock(return_value={"ok": True, "key": "PROJ-7"})
    toolkit.jira_add_comment = AsyncMock(return_value={})
    toolkit.jira_transition_to = AsyncMock(return_value={})
    toolkit.jira_get_issue = AsyncMock(return_value={"status": "ok", "data": {"fields": {}}})
    return toolkit


async def test_toolkit_writer_calls(settings: JiraSyncSettings) -> None:
    from parrot_tools.jiratoolkit import JiraAuthenticationError

    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    assert await writer.find_by_label("ledger-issue-abc") == []
    assert toolkit.jira_search_issues.await_args.kwargs["jql"] == ('project = "PROJ" AND labels = "ledger-issue-abc"')

    key = await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key="PROJ-1")
    assert key == "PROJ-7"
    assert toolkit.jira_create_issue.await_args.kwargs["parent"] == "PROJ-1"

    finish_call_start = len(toolkit.mock_calls)
    toolkit.jira_transition_to.side_effect = [ValueError("x"), {}]
    assert await writer.finish("PROJ-7", ["Done", "Resolved"], "closed") == "Resolved"
    toolkit.jira_add_comment.assert_awaited_once_with("PROJ-7", "closed")
    assert [call[0] for call in toolkit.mock_calls[finish_call_start:]] == [
        "jira_transition_to",
        "jira_transition_to",
        "jira_get_issue",
        "jira_add_comment",
    ]
    assert [call.args for call in toolkit.jira_transition_to.await_args_list] == [
        ("PROJ-7", "Done"),
        ("PROJ-7", "Resolved"),
    ]

    toolkit.jira_add_comment.reset_mock()
    toolkit.jira_transition_to.reset_mock(side_effect=True)
    toolkit.jira_transition_to.side_effect = [ValueError("x"), ValueError("y")]
    assert await writer.finish("PROJ-7", ["Done", "Resolved"], "closed again") is None
    toolkit.jira_add_comment.assert_not_awaited()

    toolkit.jira_search_issues.return_value = {"status": "error", "message": "search failed"}
    with pytest.raises(RuntimeError, match="search failed"):
        await writer.find_by_label("ledger-issue-abc")

    toolkit.jira_search_issues.side_effect = JiraAuthenticationError("bad token")
    with pytest.raises(JiraSyncUnavailable, match="bad token"):
        await writer.find_by_label("ledger-issue-abc")

    toolkit.jira_create_issue.side_effect = JiraAuthenticationError("create auth")
    with pytest.raises(JiraSyncUnavailable, match="create auth"):
        await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key=None)

    toolkit.jira_add_comment.side_effect = JiraAuthenticationError("comment auth")
    toolkit.jira_transition_to.side_effect = None
    toolkit.jira_transition_to.return_value = {}
    with pytest.raises(JiraSyncUnavailable, match="comment auth"):
        await writer.finish("PROJ-7", ["Done"], "closed")

    toolkit.jira_add_comment.side_effect = None
    toolkit.jira_transition_to.side_effect = JiraAuthenticationError("transition auth")
    with pytest.raises(JiraSyncUnavailable, match="transition auth"):
        await writer.finish("PROJ-7", ["Done"], "closed")


async def test_push_parent_field_custom() -> None:
    settings = JiraSyncSettings(project="PROJ", parent_field="customfield_10014")
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    assert (
        await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key="PROJ-1")
        == "PROJ-7"
    )
    kwargs = toolkit.jira_create_issue.await_args.kwargs
    assert kwargs["fields"] == {"customfield_10014": "PROJ-1"}
    assert "parent" not in kwargs


async def test_toolkit_writer_create_requires_key(settings: JiraSyncSettings) -> None:
    toolkit = _stub_toolkit()
    toolkit.jira_create_issue.return_value = {"ok": True}
    writer = JiraToolkitWriter(toolkit, settings)

    with pytest.raises(RuntimeError, match="did not include a key"):
        await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key=None)


def test_build_writer_missing_tools(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None:
    monkeypatch.setitem(sys.modules, "parrot_tools.jiratoolkit", None)
    with pytest.raises(JiraSyncUnavailable, match="ai-parrot-tools"):
        build_writer(settings)


def test_build_writer_missing_credentials(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None:
    import parrot_tools.jiratoolkit

    class _MissingCredentialsToolkit:
        jira = None
        _auth_error = "no token"

        def __init__(self, *, default_project: str) -> None:
            assert default_project == "PROJ"

    monkeypatch.setattr(parrot_tools.jiratoolkit, "JiraToolkit", _MissingCredentialsToolkit)
    with pytest.raises(JiraSyncUnavailable, match="no token"):
        build_writer(settings)


def test_build_writer_rejected_credentials(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None:
    import parrot_tools.jiratoolkit

    def _reject_credentials(*, default_project: str) -> None:
        assert default_project == "PROJ"
        raise parrot_tools.jiratoolkit.JiraAuthenticationError("401 Unauthorized")

    monkeypatch.setattr(parrot_tools.jiratoolkit, "JiraToolkit", _reject_credentials)
    with pytest.raises(JiraSyncUnavailable, match="rejected.*401 Unauthorized"):
        build_writer(settings)


class _ClientError(Exception):
    """Stand-in for pycontribs ``JIRAError``: a raw client error carrying the HTTP status."""

    def __init__(self, status_code: int) -> None:
        super().__init__(f"JiraError HTTP {status_code}")
        self.status_code = status_code


async def test_toolkit_writer_raw_401_is_unavailable(settings: JiraSyncSettings) -> None:
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    toolkit.jira_search_issues.return_value = {"status": "error", "message": "JiraError HTTP 401 url: x"}
    with pytest.raises(JiraSyncUnavailable, match="HTTP 401"):
        await writer.find_by_label("ledger-issue-abc")

    toolkit.jira_create_issue.side_effect = _ClientError(401)
    with pytest.raises(JiraSyncUnavailable, match="HTTP 401"):
        await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key=None)

    toolkit.jira_add_comment.side_effect = _ClientError(401)
    toolkit.jira_transition_to.return_value = {}
    with pytest.raises(JiraSyncUnavailable, match="HTTP 401"):
        await writer.finish("PROJ-7", ["Done"], "closed")

    toolkit.jira_create_issue.side_effect = _ClientError(400)
    with pytest.raises(_ClientError):
        await writer.create(issue_type="Task", summary="s", description="d", labels=["l"], parent_key=None)


def test_build_writer_client_construction_failure(monkeypatch: pytest.MonkeyPatch, settings: JiraSyncSettings) -> None:
    import parrot_tools.jiratoolkit

    def _unreachable(*, default_project: str) -> None:
        raise ConnectionError("host unreachable")

    monkeypatch.setattr(parrot_tools.jiratoolkit, "JiraToolkit", _unreachable)
    with pytest.raises(JiraSyncUnavailable, match="host unreachable"):
        build_writer(settings)


def test_import_does_not_load_parrot_tools_or_jira() -> None:
    import os
    import subprocess

    environment = {**os.environ, "PYTHONPATH": os.pathsep.join(entry for entry in sys.path if entry)}
    completed = subprocess.run(
        [
            sys.executable,
            "-c",
            (
                "import sys; "
                "import parrot.knowledge.wiki.ledger.jira_export; "
                "loaded = [m for m in sys.modules if m in ('parrot_tools', 'jira') "
                "or m.startswith(('parrot_tools.', 'jira.'))]; "
                "assert not loaded, loaded"
            ),
        ],
        capture_output=True,
        env=environment,
        text=True,
        timeout=15,
    )
    assert completed.returncode == 0, completed.stderr


async def test_finish_without_reachable_status_never_comments(
    service: LedgerService, settings: JiraSyncSettings
) -> None:
    """A Task that cannot reach any status is never commented, however often the push runs (issue 6c33)."""
    issue_id = await _open(service, "stuck-task")
    jira = FakeJira()
    first = await push(service, jira, settings)
    task_key = first.outcomes[0].jira_key
    assert task_key is not None

    assert await service.close_issue(issue_id, "done", "agent:test")
    jira.finishable = False

    for _ in range(3):
        report = await push(service, jira, settings)
        assert len(report.outcomes) == 1
        assert report.outcomes[0].outcome == "error"
        assert report.outcomes[0].jira_key == task_key
    assert jira.issues[task_key]["comments"] == []


async def test_toolkit_writer_finish_400_tries_next_status(settings: JiraSyncSettings) -> None:
    """A transition refused with HTTP 400 moves on to the next status; the comment follows the reached one."""
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    toolkit.jira_transition_to.side_effect = [_ClientError(400), {}]
    assert await writer.finish("PROJ-7", ["Done", "Resolved"], "closed") == "Resolved"
    assert [call.args for call in toolkit.jira_transition_to.await_args_list] == [
        ("PROJ-7", "Done"),
        ("PROJ-7", "Resolved"),
    ]
    toolkit.jira_add_comment.assert_awaited_once_with("PROJ-7", "closed")


async def test_toolkit_writer_finish_other_client_error_propagates(settings: JiraSyncSettings) -> None:
    """A non-400, non-auth client error is raised as-is (not JiraSyncUnavailable) and nothing is commented."""
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    toolkit.jira_transition_to.side_effect = _ClientError(500)
    with pytest.raises(_ClientError):
        await writer.finish("PROJ-7", ["Done"], "closed")
    toolkit.jira_add_comment.assert_not_awaited()


async def test_push_link_failure_keeps_created_key(
    service: LedgerService, settings: JiraSyncSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """When link_issue raises after the create, the error outcome names the created Jira key (issue 50ac)."""
    issue_id = await _open(service, "link-raises")

    async def _raise_link(self: LedgerService, *args: Any, **kwargs: Any) -> bool:
        raise RuntimeError("ledger write failed")

    monkeypatch.setattr(LedgerService, "link_issue", _raise_link)
    jira = FakeJira()
    report = await push(service, jira, settings)
    assert len(report.outcomes) == 1
    outcome = report.outcomes[0]
    assert outcome.issue_id == issue_id
    assert outcome.outcome == "error"
    assert outcome.jira_key is not None
    assert outcome.jira_key.startswith("PROJ-")
    assert outcome.jira_key in jira.issues
    assert "ledger write failed" in outcome.detail


async def test_push_link_false_is_error(
    service: LedgerService, settings: JiraSyncSettings, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A False return from link_issue is an error outcome carrying the key, never 'created' (issue 50ac)."""
    issue_id = await _open(service, "link-false")

    async def _false_link(self: LedgerService, *args: Any, **kwargs: Any) -> bool:
        return False

    monkeypatch.setattr(LedgerService, "link_issue", _false_link)
    jira = FakeJira()
    report = await push(service, jira, settings)
    assert len(report.outcomes) == 1
    outcome = report.outcomes[0]
    assert outcome.issue_id == issue_id
    assert outcome.outcome == "error"
    assert outcome.jira_key is not None
    assert outcome.jira_key.startswith("PROJ-")
    assert outcome.jira_key in jira.issues
    assert "link could not be recorded" in outcome.detail


def test_task_summary_single_line() -> None:
    """Newlines and other whitespace runs in the title collapse into one space (Jira rejects multi-line summaries)."""
    row = {"issue_id": "issue:aaaaaaaaaaaa", "title": "first line\nsecond   line\tthird"}
    summary = _task_summary(row)
    assert "\n" not in summary
    assert summary == "[aaaaaaaaaaaa] first line second line third"


def test_task_description_capped_keeps_meta() -> None:
    """A huge body is truncated with a marker; the metadata block is never cut and the cap holds."""
    row = {
        "issue_id": "issue:bbbbbbbbbbbb",
        "kind": "bug",
        "severity": "major",
        "discovered_from": "spec:FEAT-986",
        "about": ["sym:a.py#x"],
    }
    description = _task_description(row, "x" * 100_000)
    assert len(description) <= 32000
    assert description.endswith("Issue ID: issue:bbbbbbbbbbbb")
    assert "Kind: bug" in description
    assert "[… truncated; the full text is in the ledger issue]" in description


async def test_toolkit_writer_epic_suppresses_defaults(settings: JiraSyncSettings) -> None:
    """Epic creation passes empty components/due_date/original_estimate; Task creation passes none of them."""
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)

    await writer.create(
        issue_type=settings.epic_issue_type, summary="epic", description="d", labels=["l"], parent_key=None
    )
    epic_kwargs = toolkit.jira_create_issue.await_args.kwargs
    assert epic_kwargs["components"] == []
    assert epic_kwargs["due_date"] == ""
    assert epic_kwargs["original_estimate"] == ""

    await writer.create(issue_type="Task", summary="task", description="d", labels=["l"], parent_key=None)
    task_kwargs = toolkit.jira_create_issue.await_args.kwargs
    assert "components" not in task_kwargs
    assert "due_date" not in task_kwargs
    assert "original_estimate" not in task_kwargs


async def test_toolkit_writer_finish_does_not_repeat_comment(settings: JiraSyncSettings) -> None:
    """A comment the Task already carries is not posted again; a failed read posts it (issue 1b2b)."""
    toolkit = _stub_toolkit()
    writer = JiraToolkitWriter(toolkit, settings)
    toolkit.jira_get_issue.return_value = {
        "status": "ok",
        "data": {"fields": {"comment": {"comments": [{"body": "line one\r\nline two"}]}}},
    }
    assert await writer.finish("PROJ-7", ["Done"], "line one\nline two") == "Done"
    toolkit.jira_add_comment.assert_not_awaited()

    toolkit.jira_get_issue.side_effect = RuntimeError("read failed")
    assert await writer.finish("PROJ-7", ["Done"], "line one\nline two") == "Done"
    toolkit.jira_add_comment.assert_awaited_once()

    toolkit.jira_get_issue.side_effect = _ClientError(401)
    with pytest.raises(JiraSyncUnavailable):
        await writer.finish("PROJ-7", ["Done"], "other")


async def test_push_reports_epic_when_task_create_fails(service: LedgerService, settings: JiraSyncSettings) -> None:
    """The Epic created in a run is reported even though its Task could not be created (issue 40ac)."""
    await _open(service, "task-fails")

    class _NoTasks(FakeJira):
        async def create(self, **kwargs: Any) -> str:
            if kwargs["issue_type"] == settings.task_issue_type:
                raise RuntimeError("task refused")
            return await super().create(**kwargs)

    report = await push(service, _NoTasks(), settings)
    assert [outcome.outcome for outcome in report.outcomes] == ["error"]
    assert len(report.epics) == 1


async def test_push_dry_run_lists_epics_to_create(service: LedgerService, settings: JiraSyncSettings) -> None:
    """A dry run names each group needing an Epic once, and none once a sibling records it (issue c1b0)."""
    await _open(service, "dry-one")
    await _open(service, "dry-two")
    first = await push(service, None, settings, dry_run=True)
    assert len(first.outcomes) == 2
    assert len(first.epics_to_create) == len({outcome.group for outcome in first.outcomes})

    await push(service, FakeJira(), settings)
    await _open(service, "dry-three")
    later = await push(service, None, settings, dry_run=True)
    assert [outcome.outcome for outcome in later.outcomes] == ["would-create"]
    assert later.epics_to_create == []


def test_finish_comment_caps_long_reason() -> None:
    """An over-long reason is cut; the lines after it survive and the cap holds (issue b476)."""
    comment = _finish_comment(
        {"status": "closed", "closed_reason": "r" * 100_000, "resolved_by": "commit:abc", "closed_by": "agent:x"}
    )
    assert len(comment) <= 32000
    assert "[… truncated]" in comment
    assert comment.endswith("Resolved by: commit:abc\nClosed by: agent:x")


async def test_deferred_group_is_created_once_ownership_is_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A group deferred for an unknown earlier owner gets its Bug on a later delivery, once."""
    origin, first, _ = _jira_delivery_repositories(tmp_path)
    jira = FakeJira()
    monkeypatch.setattr("parrot.knowledge.wiki.ledger.integration._sandboxed", lambda: False)
    monkeypatch.setattr("parrot.sdd.jira_auto.build_writer", lambda _settings: jira)
    service = _delivery_service(first)

    async def _deliver() -> None:
        outbox, batch = await _sealed_delivery(first)
        assert (await LedgerIntegrator(first, outbox).integrate(batch)).status == "delivered"

    def _shared_files(prefix: str) -> list[str]:
        return _repository_git(origin, "ls-tree", "-r", "--name-only", "refs/heads/dev", "--", prefix).splitlines()

    await _open(service, "unknown owner", "task:TASK-9999")
    await _open(service, "new group", "spec:FEAT-1700")
    await _deliver()
    assert jira.calls == []
    assert _shared_files("sdd/state/jira-auto-deferred") == ["sdd/state/jira-auto-deferred/FEAT-1700.json"]

    # The feature's own index appears and does not list the unknown task.
    _repository_git(first, "pull", "--ff-only", "origin", "dev")
    index = first / "sdd" / "tasks" / "index" / "feat-1700.json"
    index.write_text(json.dumps({"feature_id": "FEAT-1700", "tasks": [{"id": "TASK-1700"}]}), encoding="utf-8")
    _repository_git(first, "add", "sdd/tasks/index")
    _repository_git(first, "commit", "-m", "add task index")
    _repository_git(first, "push", "origin", "dev")

    await _open(service, "unrelated", "direct:note")
    await _deliver()
    await _open(service, "another", "direct:note-two")
    await _deliver()

    assert [call[0] for call in jira.calls].count("create") == 1
    assert _shared_files("sdd/state/jira-auto-deferred") == []
    assert _shared_files("sdd/state/jira-auto/group") == ["sdd/state/jira-auto/group/FEAT-1700.json"]
