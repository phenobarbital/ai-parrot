"""FEAT-986: ledger -> Jira exporter (planner, push, toolkit writer)."""

from __future__ import annotations

import sys
from collections.abc import Sequence
from typing import Any

import pytest  # noqa: F401

from parrot.knowledge.wiki.ledger import jira_export  # noqa: F401
from parrot.knowledge.wiki.ledger.jira_export import UNASSIGNED_GROUP, group_label, issue_label, plan_sync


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
        issue = self.issues.setdefault(key, {"status": "To Do", "comments": []})
        issue["comments"].append(comment)
        if self.finishable and statuses:
            issue["status"] = statuses[0]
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
