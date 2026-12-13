"""Regression cases for FEAT-627 LedgerService.list_issues."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from parrot.knowledge.wiki.ledger.index import LedgerIndex
from parrot.knowledge.wiki.ledger.log import LedgerLog
from parrot.knowledge.wiki.ledger.service import LedgerService
from parrot.knowledge.wiki.ledger.store import LedgerStore
from parrot.knowledge.wiki.store import SQLitePragmaPolicy


@pytest.fixture
def service(tmp_path: Path) -> LedgerService:
    """A LedgerService over an isolated temporary ledger root."""
    ledger_dir = tmp_path / ".parrot" / "ledger"
    ledger_dir.mkdir(parents=True)
    store = LedgerStore(
        ledger_dir / "ledger.db", wiki_name="ledger", sqlite_policy=SQLitePragmaPolicy(busy_timeout_s=1.0)
    )
    log = LedgerLog(str(ledger_dir / "events.jsonl"))
    return LedgerService(LedgerIndex(store, log), store, log, tmp_path)


async def _seed(service: LedgerService) -> dict[str, str]:
    ids = {
        "open_minor": await service.open_issue("Open minor", "b", "bug", "minor", "t:1", ["sym:a/x.py#f"]),
        "open_major": await service.open_issue("Open major", "b", "tech_debt", "major", "t:2", ["sym:b/y.py#g"]),
        "claimed": await service.open_issue("Claimed", "b", "bug", "minor", "t:3", ["sym:a/z.py#h"]),
        "closed": await service.open_issue("Closed", "b", "bug", "minor", "t:4", ["sym:a/c.py#i"]),
    }
    assert await service.claim(ids["claimed"], "agent:x")
    assert await service.close_issue(ids["closed"], "done", "agent:x")
    return ids


async def test_status_filters_and_order(service: LedgerService) -> None:
    ids = await _seed(service)
    rows = await service.list_issues()
    got = [r["issue_id"] for r in rows]
    assert set(got) == {ids["open_minor"], ids["open_major"], ids["claimed"]}
    assert got[0] == ids["open_major"]
    assert got[1:] == sorted(got[1:])
    claimed = next(r for r in rows if r["issue_id"] == ids["claimed"])
    assert claimed["claimed_by"] == "agent:x"
    closed = await service.list_issues(["closed"])
    assert [r["issue_id"] for r in closed] == [ids["closed"]]
    assert await service.list_issues([]) == []


async def test_kind_and_about_prefix_filters(service: LedgerService) -> None:
    ids = await _seed(service)
    rows = await service.list_issues(kind="tech_debt")
    assert [r["issue_id"] for r in rows] == [ids["open_major"]]
    rows = await service.list_issues(about_prefix="sym:a/")
    assert {r["issue_id"] for r in rows} == {ids["open_minor"], ids["claimed"]}
    assert await service.list_issues(about_prefix="sym:nope") == []


async def test_ready_work_unchanged(service: LedgerService) -> None:
    ids = await _seed(service)
    rows = await service.ready_work()
    assert {r["issue_id"] for r in rows} == {ids["open_minor"], ids["open_major"]}


async def test_group_ids_survive_display_filters(service: LedgerService) -> None:
    """Keep full open-pool IDs when kind, severity, and about filters hide members."""
    first = await service.open_issue("First", "b", "tech_debt", "major", "spec:FEAT-901", ["sym:pkg/a.py#first"])
    bridge = await service.open_issue(
        "Bridge", "b", "bug", "minor", "spec:FEAT-901", ["sym:pkg/a.py#bridge", "sym:pkg/b.py#bridge"]
    )
    third = await service.open_issue("Third", "b", "bug", "minor", "spec:FEAT-901", ["sym:pkg/b.py#third"])

    all_rows = {row["issue_id"]: row for row in await service.list_issues()}
    expected_group = all_rows[first]["fix_group_id"]
    assert expected_group == all_rows[bridge]["fix_group_id"] == all_rows[third]["fix_group_id"]

    kind_rows = await service.list_issues(kind="tech_debt")
    severity_rows = await service.list_issues(severity="minor")
    about_rows = await service.list_issues(about_prefix="sym:pkg/b.py")

    assert [(row["issue_id"], row["fix_group_id"]) for row in kind_rows] == [(first, expected_group)]
    assert {row["fix_group_id"] for row in severity_rows} == {expected_group}
    assert {row["issue_id"] for row in about_rows} == {bridge, third}
    assert {row["fix_group_id"] for row in about_rows} == {expected_group}


async def test_feature_ownership_and_statuses(service: LedgerService) -> None:
    """Resolve spec, task, and review provenance without changing other row shapes."""
    index_dir = service.shared_root / "sdd" / "tasks" / "index"
    index_dir.mkdir(parents=True)
    (index_dir / "feature.json").write_text(
        json.dumps({"feature_id": "FEAT-911", "tasks": [{"id": "TASK-101"}, {"id": "TASK-102"}]}), encoding="utf-8"
    )
    direct = await service.open_issue("Direct", "b", "bug", "major", "spec:FEAT-900", ["sym:pkg/direct.py#f"])
    task = await service.open_issue("Task", "b", "bug", "minor", "task:TASK-101", ["sym:pkg/task.py#f"])
    review = await service.open_issue("Review", "b", "bug", "minor", "review:TASK-102", ["sym:pkg/review.py#f"])
    closed = await service.open_issue("Closed", "b", "bug", "minor", "task:TASK-101", ["sym:pkg/closed.py#f"])
    assert await service.claim(review, "agent:test")
    assert await service.close_issue(closed, "done", "agent:test")

    rows = {row["issue_id"]: row for row in await service.list_issues()}
    closed_row = (await service.list_issues(["closed"]))[0]

    assert rows[direct]["feature_id"] == "FEAT-900"
    assert rows[task]["feature_id"] == rows[review]["feature_id"] == closed_row["feature_id"] == "FEAT-911"
    assert rows[task]["fix_group_id"] is not None
    assert rows[review]["fix_group_id"] is None
    assert closed_row["fix_group_id"] is None
    assert "fix_group_id" not in (await service.ready_work())[0]
    assert "feature_id" not in (await service.get_issue(task))


async def test_bad_or_ambiguous_feature_indexes(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep listing available for malformed, unreadable, and conflicting indexes."""
    index_dir = service.shared_root / "sdd" / "tasks" / "index"
    index_dir.mkdir(parents=True)
    (index_dir / "valid.json").write_text(
        json.dumps({"feature_id": "FEAT-920", "tasks": [{"id": "TASK-201"}, {"id": "TASK-202"}]}), encoding="utf-8"
    )
    (index_dir / "same-owner.json").write_text(
        json.dumps({"feature_id": "FEAT-920", "tasks": [{"id": "TASK-201"}]}), encoding="utf-8"
    )
    (index_dir / "conflict.json").write_text(
        json.dumps({"feature_id": "FEAT-921", "tasks": [{"id": "TASK-202"}]}), encoding="utf-8"
    )
    (index_dir / "invalid-shape.json").write_text(json.dumps(["not an index"]), encoding="utf-8")
    (index_dir / "invalid.json").write_text("{", encoding="utf-8")
    (index_dir / "invalid-encoding.json").write_bytes(b"\xff")
    # json.loads raises ValueError (not JSONDecodeError) past the int-digit limit, and RecursionError when deep.
    (index_dir / "huge-int.json").write_text(
        '{"feature_id": "FEAT-923", "tasks": [{"id": "TASK-201"}], "n": ' + "1" * 5000 + "}", encoding="utf-8"
    )
    (index_dir / "deep.json").write_text("[" * 100_000, encoding="utf-8")
    unreadable = index_dir / "unreadable.json"
    unreadable.write_text(json.dumps({"feature_id": "FEAT-922", "tasks": []}), encoding="utf-8")

    original_read_text = Path.read_text

    def raise_for_one_index(path: Path, *args: object, **kwargs: object) -> str:
        if path == unreadable:
            raise OSError("simulated unreadable index")
        return original_read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", raise_for_one_index)
    unique = await service.open_issue("Unique", "b", "bug", "minor", "task:TASK-201", ["sym:pkg/one.py#f"])
    ambiguous = await service.open_issue("Ambiguous", "b", "bug", "minor", "review:TASK-202", ["sym:pkg/two.py#f"])
    unknown = await service.open_issue("Unknown", "b", "bug", "minor", "task:TASK-999", ["sym:pkg/three.py#f"])

    rows = {row["issue_id"]: row for row in await service.list_issues()}

    assert rows[unique]["feature_id"] == "FEAT-920"
    assert rows[ambiguous]["feature_id"] is None
    assert rows[unknown]["feature_id"] is None


async def test_listing_read_bounds(service: LedgerService, monkeypatch: pytest.MonkeyPatch) -> None:
    """Read one snapshot and perform at most one visible-source ownership scan."""
    visible = await service.open_issue("Visible", "b", "tech_debt", "minor", "spec:FEAT-930", ["sym:pkg/a.py#f"])
    await service.open_issue("Hidden", "b", "bug", "minor", "task:TASK-301", ["sym:pkg/b.py#f"])
    all_issues = AsyncMock(wraps=service._all_issues)
    monkeypatch.setattr(service, "_all_issues", all_issues)
    lookup_calls: list[set[str]] = []

    def lookup(task_ids: set[str]) -> dict[str, str]:
        lookup_calls.append(task_ids)
        return {"TASK-301": "FEAT-930"}

    monkeypatch.setattr(service, "_task_feature_ids_sync", lookup)
    rows = await service.list_issues(kind="tech_debt")

    assert [row["issue_id"] for row in rows] == [visible]
    all_issues.assert_awaited_once()
    assert lookup_calls == []

    all_issues.reset_mock()
    rows = await service.list_issues(kind="bug")

    assert len(rows) == 1
    all_issues.assert_awaited_once()
    assert lookup_calls == [{"TASK-301"}]
